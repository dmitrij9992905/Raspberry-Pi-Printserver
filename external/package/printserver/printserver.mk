PRINTSERVER_VERSION = 1.3.4
PRINTSERVER_SITE = $(BR2_EXTERNAL_PRINTSERVER_PATH)/../web
PRINTSERVER_SITE_METHOD = local
PRINTSERVER_LICENSE = MIT
PRINTSERVER_DEPENDENCIES = python3 python-pillow

define PRINTSERVER_BUILD_CMDS
    $(TARGET_CC) $(TARGET_CFLAGS) -Wall -Wextra -Werror -o $(@D)/gpio-reset \
        $(BR2_EXTERNAL_PRINTSERVER_PATH)/../board/raspberrypi/gpio-reset.c
endef

define PRINTSERVER_INSTALL_TARGET_CMDS
    mkdir -p $(TARGET_DIR)/oem/app
    cp -a $(@D)/*.py $(@D)/static $(@D)/templates $(TARGET_DIR)/oem/app/
    $(INSTALL) -D -m 0755 $(@D)/gpio-reset $(TARGET_DIR)/usr/sbin/gpio-reset
endef
$(eval $(generic-package))
