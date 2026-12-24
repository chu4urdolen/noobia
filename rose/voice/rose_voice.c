#define _GNU_SOURCE
#define _POSIX_C_SOURCE 200809L

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <math.h>
#include <pthread.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#include "hue_client.h"
#include "voice_remote.h"
#include "voice_stage.h"

#define DEFAULT_SINK "@DEFAULT_AUDIO_SINK@"

static const char *env_or_default(const char *name, const char *fallback)
{
    const char *value = getenv(name);
    return value != NULL && *value != '\0' ? value : fallback;
}

static long long monotonic_milliseconds(void)
{
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return (long long)now.tv_sec * 1000LL + now.tv_nsec / 1000000L;
}

static void stage_log(const char *stage, size_t sentence, const char *executor,
                      const char *status, long long started)
{
    fprintf(stderr, "[voice] stage=%s sentence=%zu executor=%s status=%s duration_ms=%lld\n",
            stage, sentence + 1, executor, status, monotonic_milliseconds() - started);
}

static int wait_for_child(pid_t pid, const char *name)
{
    int status;

    while (waitpid(pid, &status, 0) < 0) {
        if (errno == EINTR) continue;
        perror("waitpid");
        return -1;
    }
    if (WIFEXITED(status) && WEXITSTATUS(status) == 0) return 0;
    if (WIFEXITED(status)) {
        fprintf(stderr, "%s exited with status %d\n", name, WEXITSTATUS(status));
    } else if (WIFSIGNALED(status)) {
        fprintf(stderr, "%s terminated by signal %d\n", name, WTERMSIG(status));
    }
    return -1;
}

static char *join_arguments(int argc, char **argv)
{
    size_t length = 1;
    char *text;
    char *cursor;

    for (int i = 1; i < argc; i++) {
        if (strlen(argv[i]) > SIZE_MAX - length - 1) return NULL;
        length += strlen(argv[i]) + 1;
    }
    text = malloc(length);
    if (text == NULL) return NULL;
    cursor = text;
    for (int i = 1; i < argc; i++) {
        size_t part_length = strlen(argv[i]);
        memcpy(cursor, argv[i], part_length);
        cursor += part_length;
        if (i + 1 < argc) *cursor++ = ' ';
    }
    *cursor = '\0';
    return text;
}

static void parse_hue_color(unsigned int *red, unsigned int *green, unsigned int *blue)
{
    const char *value = env_or_default("ROSE_HUE_COLOR", "40,255,100");
    unsigned int r, g, b;
    if (sscanf(value, "%u,%u,%u", &r, &g, &b) == 3 && r <= 255 && g <= 255 && b <= 255) {
        *red = r; *green = g; *blue = b;
    } else {
        *red = 40; *green = 255; *blue = 100;
    }
}

static char **split_sentences(char *text, size_t *count)
{
    size_t capacity = 8;
    char **sentences = malloc(capacity * sizeof(*sentences));
    char *start = text;
    if (sentences == NULL) return NULL;
    *count = 0;
    while (*start != '\0') {
        while (*start == ' ' || *start == '\t' || *start == '\r' || *start == '\n') start++;
        if (*start == '\0') break;
        if (*count == capacity) {
            capacity *= 2;
            char **larger = realloc(sentences, capacity * sizeof(*sentences));
            if (larger == NULL) { free(sentences); return NULL; }
            sentences = larger;
        }
        sentences[(*count)++] = start;
        while (*start != '\0') {
            if ((*start == '.' || *start == '?' || *start == '!') &&
                (start[1] == '\0' || start[1] == ' ' || start[1] == '\t' ||
                 start[1] == '\r' || start[1] == '\n')) {
                start++;
                while (*start == ' ' || *start == '\t' || *start == '\r' || *start == '\n')
                    *start++ = '\0';
                break;
            }
            start++;
        }
    }
    return sentences;
}

#define HOP_SECONDS 0.125               /* one light level per hop of sound */
#define SOUND_DELAY_MS 200              /* from the first write to the first sound */
#define SILENCE_MS 20
#define MAX_SLOTS 4

/* One sentence. Any slot may make it; the first finished recording wins. */
struct item {
    char text_path[PATH_MAX];
    char wet_path[PATH_MAX];
    bool ready;
    bool given_up;
    int running;
    int tries;
    int failures;
    bool owner_fast;
    long long claimed;
};

struct speech;

/* One place that can make a sentence: Nexus (twice), Argus, and this machine. */
struct slot {
    struct speech *speech;
    const contact *worker;              /* NULL: this machine */
    bool fast;
    bool down;
    pthread_t thread;
};

/* The light levels of one sentence, at its place in the one continuous sound. */
struct glow {
    unsigned long long start;           /* in frames */
    unsigned char *levels;
    size_t count;
};

struct speech {
    char directory[256];
    struct item *items;
    size_t count;
    size_t playing;
    struct slot slots[MAX_SLOTS];
    size_t slot_count;
    const contact *sender;
    const char *local_name;
    struct glow *glows;
    size_t glow_count;
    unsigned int rate;
    long long sound_started;            /* 0: nothing played yet */
    bool finished;
    pthread_mutex_t mutex;
    pthread_cond_t changed;
};

static void wait_changed(struct speech *speech, long milliseconds)
{
    struct timespec until;
    clock_gettime(CLOCK_REALTIME, &until);
    until.tv_nsec += milliseconds * 1000000L;
    until.tv_sec += until.tv_nsec / 1000000000L;
    until.tv_nsec %= 1000000000L;
    pthread_cond_timedwait(&speech->changed, &speech->mutex, &until);
}

/* Which sentence this slot should make now; -1 for none. The caller holds the mutex.
 * A fast slot first rescues a sentence that is needed next and is with a slow machine, then
 * takes the next one nobody has. A slow slot keeps away from the two that are needed first. */
static long pick(const struct speech *speech, const struct slot *slot)
{
    long long now = monotonic_milliseconds();
    bool fast_alive = false;
    for (size_t i = 0; i < speech->slot_count; i++)
        fast_alive |= speech->slots[i].fast && !speech->slots[i].down;
    for (int late = 0; late < 2; late++) {
        for (size_t i = speech->playing; i < speech->count; i++) {
            const struct item *item = &speech->items[i];
            if (item->ready || item->given_up || item->running != 1 || item->tries > 3) continue;
            if (late == 0 && i > speech->playing + 1) break;
            if ((slot->fast && !item->owner_fast && now - item->claimed > 1500) ||
                now - item->claimed > 10000) return (long)i;
        }
        for (size_t i = speech->playing; late == 0 && i < speech->count; i++) {
            const struct item *item = &speech->items[i];
            if (item->ready || item->given_up || item->running > 0) continue;
            if (slot->fast || !fast_alive || i >= speech->playing + 2) return (long)i;
        }
    }
    return -1;
}

static int make_sentence(struct slot *slot, const char *text, const char *dry, const char *wet)
{
    int result = slot->worker != NULL ?
        voice_remote_run(slot->worker, slot->speech->sender, VOICE_TASK_PIPER, text, dry) :
        voice_stage_piper(text, dry);
    if (result == 0) result = voice_stage_sox(dry, wet);
    unlink(dry);
    if (result != 0) unlink(wet);
    return result;
}

static void *slot_main(void *argument)
{
    struct slot *slot = argument;
    struct speech *speech = slot->speech;
    const char *executor = slot->worker ? slot->worker->name : speech->local_name;
    int misses = 0;

    if (slot->worker == NULL)           /* playing and listening go first on this machine */
        (void)setpriority(PRIO_PROCESS, (id_t)gettid(), 10);
    else if (!voice_remote_available(slot->worker, speech->sender)) {
        fprintf(stderr, "[voice] worker=%s status=unavailable\n", executor);
        misses = 2;
    }
    pthread_mutex_lock(&speech->mutex);
    while (misses < 2 && !speech->finished) {
        long index = pick(speech, slot);
        if (index < 0) { wait_changed(speech, 200); continue; }
        struct item *item = &speech->items[index];
        char dry[PATH_MAX], wet[PATH_MAX];
        int attempt = item->tries++;
        long long started = monotonic_milliseconds();
        if (item->running++ == 0) { item->claimed = started; item->owner_fast = slot->fast; }
        snprintf(dry, sizeof(dry), "%s/%ld-%d-dry.wav", speech->directory, index, attempt);
        snprintf(wet, sizeof(wet), "%s/%ld-%d-fx.wav", speech->directory, index, attempt);
        pthread_mutex_unlock(&speech->mutex);
        int result = make_sentence(slot, item->text_path, dry, wet);
        pthread_mutex_lock(&speech->mutex);
        item->running--;
        const char *status = result == 0 ? (item->ready ? "spare" : "complete") : "failed";
        if (result == 0 && !item->ready) {
            snprintf(item->wet_path, sizeof(item->wet_path), "%s", wet);
            item->ready = true;
        } else if (result == 0) unlink(wet);
        if (result != 0 && ++item->failures >= 4 && item->running == 0 && !item->ready)
            item->given_up = true;
        misses = result == 0 ? 0 : misses + (slot->worker != NULL);
        stage_log("speech", (size_t)index, executor, status, started);
        pthread_cond_broadcast(&speech->changed);
    }
    slot->down = true;
    pthread_cond_broadcast(&speech->changed);
    pthread_mutex_unlock(&speech->mutex);
    return NULL;
}

struct sound {
    unsigned char *data;
    size_t size;
    unsigned int rate, channels;
};

static unsigned int little(const unsigned char *p, int bytes)
{
    unsigned int value = 0;
    while (bytes-- > 0) value = (value << 8) | p[bytes];
    return value;
}

static int sound_load(const char *path, struct sound *sound)
{
    unsigned char head[12], chunk[8], format[16];
    FILE *file = fopen(path, "rb");
    memset(sound, 0, sizeof(*sound));
    if (file == NULL) return -1;
    if (fread(head, 1, 12, file) != 12 || memcmp(head, "RIFF", 4) || memcmp(head + 8, "WAVE", 4)) goto fail;
    while (fread(chunk, 1, 8, file) == 8) {
        unsigned int size = little(chunk + 4, 4);
        if (!memcmp(chunk, "fmt ", 4)) {
            if (size < 16 || fread(format, 1, 16, file) != 16 || little(format + 14, 2) != 16) goto fail;
            sound->channels = little(format + 2, 2);
            sound->rate = little(format + 4, 4);
            size -= 16;
        } else if (!memcmp(chunk, "data", 4)) {
            if (!sound->channels || !sound->rate || size > 268435456U) goto fail;
            size -= size % (sound->channels * 2U);
            sound->data = malloc(size ? size : 1);
            if (sound->data == NULL || fread(sound->data, 1, size, file) != size) goto fail;
            sound->size = size;
            fclose(file);
            return 0;
        }
        if (fseek(file, (long)(size + (size & 1U)), SEEK_CUR) != 0) goto fail;
    }
fail:
    free(sound->data);
    sound->data = NULL;
    fclose(file);
    return -1;
}

/* The loudness of a sentence, 20 (quiet) to 255 (its loudest moment), one value per hop. */
static unsigned char *sound_levels(const struct sound *sound, size_t *count)
{
    size_t samples = sound->size / 2;
    size_t per = (size_t)(sound->rate * HOP_SECONDS) * sound->channels;
    *count = per ? (samples + per - 1) / per : 0;
    double *loud = calloc(*count + 1, sizeof(*loud)), most = 1.0;
    unsigned char *levels = calloc(*count + 1, 1);
    if (loud == NULL || levels == NULL) { free(loud); free(levels); *count = 0; return NULL; }
    for (size_t i = 0; i < *count; i++) {
        size_t end = (i + 1) * per < samples ? (i + 1) * per : samples;
        for (size_t k = i * per; k < end; k++) {
            double sample = (int16_t)little(sound->data + k * 2, 2);
            loud[i] += sample * sample;
        }
        loud[i] = sqrt(loud[i] / (double)(end - i * per));
        if (loud[i] > most) most = loud[i];
    }
    for (size_t i = 0; i < *count; i++) levels[i] = (unsigned char)(20.0 + loud[i] / most * 235.0);
    free(loud);
    return levels;
}

/* The light follows the sound by the clock and leaves out what it is too slow for. The bridge needs
 * about 180 ms for one change, so it must never decide when the next sentence starts. */
static void *light_main(void *argument)
{
    struct speech *speech = argument;
    struct hue_config hue;
    char error[256] = "";
    unsigned int red, green, blue, updates = 0, misses = 0;
    bool owned = false, finished = false;

    if (hue_config_load(&hue) != 0) {
        fprintf(stderr, "Hue animation disabled: missing bridge configuration\n");
        return NULL;
    }
    parse_hue_color(&red, &green, &blue);
    while (misses < 5) {
        long long begun = monotonic_milliseconds();
        int level = -1;
        pthread_mutex_lock(&speech->mutex);
        finished = speech->finished;
        if (speech->sound_started != 0 && begun >= speech->sound_started) {
            unsigned long long now = (unsigned long long)(begun - speech->sound_started) * speech->rate / 1000U;
            level = 20;
            for (size_t i = speech->glow_count; i-- > 0;) {
                if (now < speech->glows[i].start) continue;
                size_t hop = (size_t)((double)(now - speech->glows[i].start) / (speech->rate * HOP_SECONDS));
                if (hop < speech->glows[i].count) level = speech->glows[i].levels[hop];
                break;
            }
        }
        pthread_mutex_unlock(&speech->mutex);
        if (finished) break;
        if (!owned && level >= 0) {
            owned = hue_lock_acquire(0, error, sizeof(error)) == 0;
            if (owned) fprintf(stderr, "[voice] hue=enabled\n");
        }
        if (owned && level >= 0) {
            if (hue_set_rgb(&hue, red, green, blue, (unsigned int)level, 0.1, error, sizeof(error)) == 0) {
                updates++;
                misses = 0;
            } else misses++;
        }
        long long left = begun + (long long)(HOP_SECONDS * 1000) - monotonic_milliseconds();
        struct timespec pause = {0, (left > 5 ? left : 5) * 1000000L};
        nanosleep(&pause, NULL);
    }
    if (misses >= 5) fprintf(stderr, "Hue animation disabled: %s\n", error);
    if (owned) {
        int dark = -1;
        for (int i = 0; i < 3 && dark != 0; i++) dark = hue_dark(&hue, error, sizeof(error));
        if (dark != 0) fprintf(stderr, "could not darken Hue target: %s\n", error);
        hue_lock_release();
        fprintf(stderr, "[voice] hue=updates successful=%u\n", updates);
    }
    return NULL;
}

/* One player for the whole speech, fed without a break. */
static pid_t player_start(const char *sink, const struct sound *sound, int *feed)
{
    int ends[2];
    char rate[16], channels[16];
    if (pipe2(ends, O_CLOEXEC) != 0) return -1;
    (void)fcntl(ends[1], F_SETPIPE_SZ, 16384);
    snprintf(rate, sizeof(rate), "%u", sound->rate);
    snprintf(channels, sizeof(channels), "%u", sound->channels);
    pid_t player = fork();
    if (player == 0) {
        dup2(ends[0], STDIN_FILENO);
        signal(SIGPIPE, SIG_DFL);
        execlp("pw-cat", "pw-cat", "--playback", "--raw", "--format", "s16", "--rate", rate,
               "--channels", channels, "--target", sink, "-", (char *)NULL);
        _exit(127);
    }
    close(ends[0]);
    if (player < 0) { close(ends[1]); return -1; }
    *feed = ends[1];
    return player;
}

static int feed_all(int feed, const unsigned char *data, size_t size)
{
    while (size > 0) {
        ssize_t wrote = write(feed, data, size);
        if (wrote < 0 && errno == EINTR) continue;
        if (wrote <= 0) return -1;
        data += wrote;
        size -= (size_t)wrote;
    }
    return 0;
}

static int play_all(struct speech *speech, const char *sink)
{
    pid_t player = -1;
    int feed = -1, result = 0;
    unsigned long long frames = 0;
    unsigned int channels = 0;
    long long started = monotonic_milliseconds();

    for (size_t index = 0; index < speech->count; index++) {
        struct item *item = &speech->items[index];
        long long waited = 0;
        pthread_mutex_lock(&speech->mutex);
        speech->playing = index;
        pthread_cond_broadcast(&speech->changed);
        while (!item->ready && !item->given_up) {
            if (player < 0) { wait_changed(speech, 200); continue; }
            pthread_mutex_unlock(&speech->mutex);       /* late: silence keeps the stream alive */
            unsigned char silence[4096] = {0};
            size_t some = speech->rate * SILENCE_MS / 1000U;
            if (some * channels * 2U > sizeof(silence)) some = sizeof(silence) / (channels * 2U);
            if (feed_all(feed, silence, some * channels * 2U) != 0) { result = -1; goto done; }
            frames += some;
            waited += SILENCE_MS;
            pthread_mutex_lock(&speech->mutex);
        }
        bool ready = item->ready;
        pthread_mutex_unlock(&speech->mutex);
        struct sound sound = {0};
        if (!ready || sound_load(item->wet_path, &sound) != 0 ||
            (player >= 0 && (sound.rate != speech->rate || sound.channels != channels))) {
            fprintf(stderr, "[voice] play sentence=%zu status=left_out\n", index + 1);
            free(sound.data);
            result = -1;                                /* say the rest all the same */
            continue;
        }
        unlink(item->wet_path);
        if (player < 0) {
            /* A short first sentence would be over before a long second one is made. */
            if (index + 1 < speech->count && (double)sound.size / (sound.rate * sound.channels * 2U) < 3.0) {
                struct item *next = &speech->items[index + 1];
                long long until = monotonic_milliseconds() + 4000;
                pthread_mutex_lock(&speech->mutex);
                while (!next->ready && !next->given_up && monotonic_milliseconds() < until) wait_changed(speech, 100);
                pthread_mutex_unlock(&speech->mutex);
            }
            player = player_start(sink, &sound, &feed);
            if (player < 0) { free(sound.data); return -1; }
            channels = sound.channels;
            pthread_mutex_lock(&speech->mutex);
            speech->rate = sound.rate;
            speech->sound_started = monotonic_milliseconds() + SOUND_DELAY_MS;
            pthread_mutex_unlock(&speech->mutex);
            fprintf(stderr, "[voice] play first_sound_ms=%lld\n", monotonic_milliseconds() - started);
        }
        size_t hops = 0;
        unsigned char *levels = sound_levels(&sound, &hops);
        pthread_mutex_lock(&speech->mutex);
        speech->glows[speech->glow_count++] = (struct glow){frames, levels, hops};
        pthread_mutex_unlock(&speech->mutex);
        fprintf(stderr, "[voice] play sentence=%zu seconds=%.1f gap_ms=%lld\n", index + 1,
                (double)sound.size / (sound.rate * channels * 2U), waited);
        int fed = feed_all(feed, sound.data, sound.size);
        frames += sound.size / (channels * 2U);
        free(sound.data);
        if (fed != 0) { fprintf(stderr, "[voice] player stopped\n"); result = -1; break; }
    }
done:
    if (feed >= 0) close(feed);
    if (player >= 0 && wait_for_child(player, "pw-cat") != 0) result = -1;
    return player < 0 ? -1 : result;
}

static void add_slot(struct speech *speech, const contact *worker, bool fast)
{
    struct slot *slot = &speech->slots[speech->slot_count++];
    slot->speech = speech;
    slot->worker = worker;
    slot->fast = fast;
}

static const contact *ai_worker(const contact_book *contacts, const char *name, const contact *sender)
{
    const contact *worker = contact_book_find(contacts, name);
    return worker == NULL || worker->role != CONTACT_AI || !strcmp(worker->name, sender->name) ? NULL : worker;
}

static void remove_directory(const char *path)
{
    DIR *directory = opendir(path);
    struct dirent *entry;
    char file[PATH_MAX];
    while (directory != NULL && (entry = readdir(directory)) != NULL) {
        snprintf(file, sizeof(file), "%s/%s", path, entry->d_name);
        if (entry->d_name[0] != '.') unlink(file);
    }
    if (directory != NULL) closedir(directory);
    rmdir(path);
}

int main(int argc, char **argv)
{
    static struct speech speech;
    static contact_book contacts;
    const char *sink = env_or_default("ROSE_AUDIO_SINK", DEFAULT_SINK);
    const char *contacts_path = env_or_default("ROSE_CONTACTS_FILE", "/etc/noobia-council/contacts.json");
    char contact_error[256];
    pthread_t light;
    bool lights = strcmp(env_or_default("ROSE_HUE_ENABLED", "0"), "0") != 0;

    if (argc < 2) {
        fprintf(stderr, "Usage: %s TEXT...\n", argv[0]);
        return EXIT_FAILURE;
    }
    signal(SIGPIPE, SIG_IGN);           /* a worker that goes away must not end her speech */
    char *text = join_arguments(argc, argv);
    char **sentences = text != NULL ? split_sentences(text, &speech.count) : NULL;
    if (sentences == NULL || speech.count == 0) {
        fprintf(stderr, "Could not build speech text\n");
        return EXIT_FAILURE;
    }
    srand((unsigned int)(time(NULL) ^ getpid()));
    speech.local_name = env_or_default("ROSE_NAME", "Rose");
    speech.items = calloc(speech.count, sizeof(*speech.items));
    speech.glows = calloc(speech.count, sizeof(*speech.glows));
    snprintf(speech.directory, sizeof(speech.directory), "%s/rose-voice-XXXXXX", env_or_default("ROSE_VOICE_TMP", "/tmp"));
    if (speech.items == NULL || speech.glows == NULL || mkdtemp(speech.directory) == NULL ||
        pthread_mutex_init(&speech.mutex, NULL) != 0 || pthread_cond_init(&speech.changed, NULL) != 0) {
        perror("rose-voice");
        return EXIT_FAILURE;
    }
    for (size_t i = 0; i < speech.count; i++) {
        snprintf(speech.items[i].text_path, PATH_MAX, "%s/%zu.txt", speech.directory, i);
        FILE *file = fopen(speech.items[i].text_path, "wb");
        if (file == NULL || fputs(sentences[i], file) < 0 || fclose(file) != 0) {
            perror("sentence file");
            remove_directory(speech.directory);
            return EXIT_FAILURE;
        }
    }
    if (contact_book_load(contacts_path, &contacts, contact_error, sizeof(contact_error)) != 0)
        fprintf(stderr, "distributed workers unavailable: %s\n", contact_error);
    else if ((speech.sender = contact_book_find(&contacts, speech.local_name)) == NULL ||
             speech.sender->role != CONTACT_AI)
        fprintf(stderr, "distributed workers unavailable: local identity %s is absent\n", speech.local_name);
    else {
        const contact *nexus = ai_worker(&contacts, "Aria", speech.sender);
        const contact *argus = ai_worker(&contacts, "Argus", speech.sender);
        if (nexus != NULL) { add_slot(&speech, nexus, true); add_slot(&speech, nexus, true); }
        if (argus != NULL) add_slot(&speech, argus, false);
    }
    add_slot(&speech, NULL, false);
    /* This machine is the last slot and the one that never gives up: without it nobody could end a wait. */
    for (size_t i = speech.slot_count; i-- > 0;) {
        if (pthread_create(&speech.slots[i].thread, NULL, slot_main, &speech.slots[i]) == 0) continue;
        if (i + 1 == speech.slot_count) { remove_directory(speech.directory); return EXIT_FAILURE; }
        pthread_mutex_lock(&speech.mutex);
        speech.slots[i].down = true;
        pthread_mutex_unlock(&speech.mutex);
    }
    if (lights && pthread_create(&light, NULL, light_main, &speech) != 0) lights = false;

    int result = play_all(&speech, sink);
    pthread_mutex_lock(&speech.mutex);
    speech.finished = true;
    pthread_cond_broadcast(&speech.changed);
    pthread_mutex_unlock(&speech.mutex);
    if (lights) pthread_join(light, NULL);
    voice_stage_stop();
    /* A slot may still wait for a machine that has gone silent; the speech is over, so do not wait for it. */
    remove_directory(speech.directory);
    fflush(NULL);
    _exit(result == 0 ? EXIT_SUCCESS : EXIT_FAILURE);
}
