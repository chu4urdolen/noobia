; Iris's own wish of 13 December 2026: a quiet breathing light while she is idle,
; and a gentle pulse when something new comes near.
; Starts the same screen and detectors as vm_police_on_all, so no sense is lost.
; The detector's poll is used, never DISTANCE_MM: a missing echo would fault the VM.
        MOVI r0, 5000
        SYS_MIXED r7, NEO_DISPLAY_START(269), r0, "Iris_formatted.gif"
        MOVI r0, 100
        MOVI r1, 250
        SYS r7, ULTRASONIC_CHANGE_START(202), r0, r1
        MOVI r0, 200
        SYS r7, LIGHT_CHANGE_START(207), r0, r1
        MOVI r1, 20
        SYS r7, MIC_RISE_START(212), r0, r1

; r0 = 0 (red), r2 = brightest breath, r3 = steps still to rest, r5 = level, r6 = rising?
        MOVI r0, 0
        MOVI r2, 12
        MOVI r3, 0
        MOVI r5, 0
        MOVI r6, 1
step:
        SYS r4, ULTRASONIC_CHANGE_POLL(206)
        JNZ r4, near
        JZ r3, breathe
        MOVI r1, 1
        SUB r3, r3, r1
        WAIT 250
        JMP step

; One breath: 12 steps up, 12 steps down, 250 ms each = 6 seconds, dim teal.
breathe:
        MOVI r1, 1
        JZ r6, falling
        ADD r5, r5, r1
        SUB r1, r5, r2
        JNZ r1, show
        MOVI r6, 0
        JMP show
falling:
        SUB r5, r5, r1
        JNZ r5, show
        MOVI r6, 1
show:
        SYS r7, LED_RGB(130), r0, r5, r5
        WAIT 250
        JMP step

; Something new is near: rise softly to 60, fall slowly, then rest 30 seconds in the dark.
near:
        MOVI r5, 0
        MOVI r6, 6
rise:
        MOVI r1, 10
        ADD r5, r5, r1
        SYS r7, LED_RGB(130), r0, r5, r5
        WAIT 60
        MOVI r1, 1
        SUB r6, r6, r1
        JNZ r6, rise
fall:
        MOVI r1, 5
        SUB r5, r5, r1
        SYS r7, LED_RGB(130), r0, r5, r5
        WAIT 120
        JNZ r5, fall
drain:
        SYS r4, ULTRASONIC_CHANGE_POLL(206)
        JNZ r4, drain
        MOVI r3, 120
        MOVI r6, 1
        JMP step
