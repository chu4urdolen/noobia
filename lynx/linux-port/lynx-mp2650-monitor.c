// SPDX-License-Identifier: GPL-2.0
/* Read-only view of Lynx's MP2650 2S buck-boost charger (i2c-1, 0x5c).
 *
 * No driver binds this chip on Lynx, so it runs on whatever its registers hold.
 * This module binds the stock DT client and exposes raw register values on
 * demand: bytes 0x00-0x15 (configuration, status, faults) and words
 * 0x16-0x28 (ADC results). It writes nothing: no configuration, no ADC enable,
 * no watchdog kick, no retries, threads or power-supply registration.
 * Register map: OnePlusOSS oplus_mp2650.h (decoded in userspace). The vendor
 * map marks 0x13/0x14 status and faults read-only; it clears faults by write,
 * so these reads do not clear a latched fault.
 */
#include <linux/device.h>
#include <linux/errno.h>
#include <linux/i2c.h>
#include <linux/kernel.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/of.h>

#define MP2650_PATH "/i2c@11d00000/mp2650-charger@5c"
#define MP2650_LAST_BYTE 0x15
#define MP2650_FIRST_WORD 0x16
#define MP2650_LAST_WORD 0x28

static bool allow_reads;
module_param(allow_reads, bool, 0400);
MODULE_PARM_DESC(allow_reads, "Explicitly allow read-only MP2650 register snapshots");

static struct device *monitored_device;
static DEFINE_MUTEX(snapshot_lock);

static ssize_t mp2650_snapshot_show(struct device *dev,
				    struct device_attribute *attr, char *buf)
{
	struct i2c_client *client = to_i2c_client(dev);
	ssize_t len = 0;
	s32 value;
	unsigned int reg;

	if (dev != monitored_device)
		return -ENODATA;
	mutex_lock(&snapshot_lock);
	for (reg = 0; reg <= MP2650_LAST_BYTE; reg++) {
		value = i2c_smbus_read_byte_data(client, reg);
		len += scnprintf(buf + len, PAGE_SIZE - len, "byte_%02x=%d\n", reg, value);
	}
	for (reg = MP2650_FIRST_WORD; reg <= MP2650_LAST_WORD; reg += 2) {
		value = i2c_smbus_read_word_data(client, reg);
		len += scnprintf(buf + len, PAGE_SIZE - len, "word_%02x=%d\n", reg, value);
	}
	mutex_unlock(&snapshot_lock);
	return len;
}
static DEVICE_ATTR_RO(mp2650_snapshot);
static struct attribute *mp2650_attrs[] = { &dev_attr_mp2650_snapshot.attr, NULL };
ATTRIBUTE_GROUPS(mp2650);

static int mp2650_probe(struct i2c_client *client)
{
	struct device_node *expected;
	bool matches;

	if (!allow_reads || monitored_device)
		return -EPERM;
	expected = of_find_node_by_path(MP2650_PATH);
	matches = expected && client->dev.of_node == expected;
	of_node_put(expected);
	if (!matches || client->addr != 0x5c || client->adapter->nr != 1 ||
	    (client->flags & I2C_CLIENT_TEN) ||
	    !of_device_is_compatible(client->dev.of_node, "oplus,mp2650-charger"))
		return -ENODEV;
	monitored_device = &client->dev;
	dev_info(&client->dev, "LYNX_MP2650_MONITOR_READY read_only=1\n");
	return 0;
}

static const struct of_device_id mp2650_match[] = {
	{ .compatible = "oplus,mp2650-charger" }, { }
};
/* No aliases: this monitor must never autoload. */
static struct i2c_driver mp2650_driver = {
	.driver = { .name = "lynx-mp2650-monitor", .of_match_table = mp2650_match,
		    .dev_groups = mp2650_groups },
	.probe_new = mp2650_probe,
};

static int __init mp2650_init(void)
{
	if (!allow_reads)
		return -EPERM;
	return i2c_add_driver(&mp2650_driver);
}

static void __exit mp2650_exit(void)
{
	i2c_del_driver(&mp2650_driver);
	monitored_device = NULL;
}

module_init(mp2650_init);
module_exit(mp2650_exit);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("Lynx read-only MP2650 charger register monitor");
