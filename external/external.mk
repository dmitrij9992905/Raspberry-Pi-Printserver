include $(sort $(wildcard $(BR2_EXTERNAL_PRINTSERVER_PATH)/package/*/*.mk))
# System Samba is independent of the application's private Python in OEM.
# Buildroot otherwise enables Samba Python bindings whenever Python is selected.
SAMBA4_CONF_OPTS += --disable-python
