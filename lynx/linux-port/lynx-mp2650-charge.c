// SPDX-License-Identifier: GPL-2.0
/* Bounded charge-current control for Lynx's MP2650 2S charger (i2c-1, 0x5c).
 *
 * Her bootloader leaves the MP2650 fast-charge current (REG02, 50 mA steps)
 * at 300 mA and nothing in Linux raises it, so she charges at ~2.5 W.
 * This module writes ONLY REG02, only to a multiple of 50 mA between
 * LYNX_MP2650_MIN_MA and max_ma (module parameter, capped at
 * LYNX_MP2650_HARD_MAX_MA), with read-back. It never touches input limits,
 * voltages, cell count, OTG, timers, watchdog, ADC or reset bits.
 * Unloading the module restores the REG02 value read at probe.
 * Register map: OnePlusOSS oplus_mp2650.h.
 */
#include <linux/device.h>
#include <linux/errno.h>
#include <linux/i2c.h>
#include <linux/kernel.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/of.h>

#define MP2650_PATH "/i2c@11d00000/mp2650-charger@5c"
#define MP2650_REG02 0x02
#define MP2650_STEP_MA 50
#define LYNX_MP2650_MIN_MA 100
#define LYNX_MP2650_HARD_MAX_MA 2000

static bool allow_writes;
static unsigned int max_ma = 1000;
module_param(allow_writes, bool, 0400);
module_param(max_ma, uint, 0400);
MODULE_PARM_DESC(allow_writes, "Explicitly allow bounded REG02 charge-current writes");
MODULE_PARM_DESC(max_ma, "Highest charge current accepted (mA, <= 2000)");

static struct i2c_client *charger;
static s32 original_reg02 = -1;
static DEFINE_MUTEX(charge_lock);

static ssize_t charge_current_ma_show(struct device *dev,
				      struct device_attribute *attr, char *buf)
{
	s32 value;

	if (!charger || dev != &charger->dev)
		return -ENODATA;
	mutex_lock(&charge_lock);
	value = i2c_smbus_read_byte_data(charger, MP2650_REG02);
	mutex_unlock(&charge_lock);
	if (value < 0)
		return value;
	return scnprintf(buf, PAGE_SIZE, "%d\n", value * MP2650_STEP_MA);
}

static ssize_t charge_current_ma_store(struct device *dev,
				       struct device_attribute *attr,
				       const char *buf, size_t count)
{
	unsigned int ma;
	s32 readback;
	int ret;

	if (!charger || dev != &charger->dev)
		return -ENODATA;
	ret = kstrtouint(buf, 10, &ma);
	if (ret)
		return ret;
	if (ma < LYNX_MP2650_MIN_MA || ma > max_ma || ma % MP2650_STEP_MA)
		return -ERANGE;
	mutex_lock(&charge_lock);
	ret = i2c_smbus_write_byte_data(charger, MP2650_REG02, ma / MP2650_STEP_MA);
	readback = ret ? ret : i2c_smbus_read_byte_data(charger, MP2650_REG02);
	mutex_unlock(&charge_lock);
	if (ret)
		return ret;
	if (readback != (s32)(ma / MP2650_STEP_MA)) {
		dev_err(dev, "LYNX_MP2650_READBACK_MISMATCH want=%u got=%d\n", ma, readback);
		return -EIO;
	}
	dev_info(dev, "LYNX_MP2650_CHARGE_CURRENT ma=%u\n", ma);
	return count;
}
static DEVICE_ATTR_RW(charge_current_ma);

static ssize_t original_charge_current_ma_show(struct device *dev,
					       struct device_attribute *attr, char *buf)
{
	if (!charger || dev != &charger->dev)
		return -ENODATA;
	return scnprintf(buf, PAGE_SIZE, "%d\n", original_reg02 * MP2650_STEP_MA);
}
static DEVICE_ATTR_RO(original_charge_current_ma);

static struct attribute *charge_attrs[] = {
	&dev_attr_charge_current_ma.attr,
	&dev_attr_original_charge_current_ma.attr,
	NULL,
};
ATTRIBUTE_GROUPS(charge);

static int charge_probe(struct i2c_client *client)
{
	struct device_node *expected;
	bool matches;
	s32 value;

	if (!allow_writes || charger)
		return -EPERM;
	expected = of_find_node_by_path(MP2650_PATH);
	matches = expected && client->dev.of_node == expected;
	of_node_put(expected);
	if (!matches || client->addr != 0x5c || client->adapter->nr != 1 ||
	    (client->flags & I2C_CLIENT_TEN) ||
	    !of_device_is_compatible(client->dev.of_node, "oplus,mp2650-charger"))
		return -ENODEV;
	value = i2c_smbus_read_byte_data(client, MP2650_REG02);
	if (value < 0)
		return value;
	original_reg02 = value;
	charger = client;
	dev_info(&client->dev, "LYNX_MP2650_CHARGE_READY original_ma=%d max_ma=%u\n",
		 value * MP2650_STEP_MA, max_ma);
	return 0;
}

static int charge_remove(struct i2c_client *client)
{
	if (client == charger && original_reg02 >= 0) {
		mutex_lock(&charge_lock);
		i2c_smbus_write_byte_data(client, MP2650_REG02, original_reg02);
		mutex_unlock(&charge_lock);
		dev_info(&client->dev, "LYNX_MP2650_CHARGE_RESTORED ma=%d\n",
			 original_reg02 * MP2650_STEP_MA);
	}
	charger = NULL;
	return 0;
}

static const struct of_device_id charge_match[] = {
	{ .compatible = "oplus,mp2650-charger" }, { }
};
/* No aliases: never autoload. */
static struct i2c_driver charge_driver = {
	.driver = { .name = "lynx-mp2650-charge", .of_match_table = charge_match,
		    .dev_groups = charge_groups },
	.probe_new = charge_probe,
	.remove = charge_remove,
};

static int __init charge_init(void)
{
	if (!allow_writes || max_ma < LYNX_MP2650_MIN_MA ||
	    max_ma > LYNX_MP2650_HARD_MAX_MA || max_ma % MP2650_STEP_MA)
		return -EPERM;
	return i2c_add_driver(&charge_driver);
}

static void __exit charge_exit(void)
{
	i2c_del_driver(&charge_driver);
}

module_init(charge_init);
module_exit(charge_exit);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("Lynx bounded MP2650 REG02 charge-current control; restores on unload");
