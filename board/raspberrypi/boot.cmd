# Shared policy. Each boot partition contains its kernel, DTB and initramfs.
mmc dev 0
wdt dev watchdog@7e100000
setenv kernel_addr_r 0x01000000
setenv ramdisk_addr_r 0x04000000
setenv fdt_addr_r 0x03000000
setenv fdt_high 0xffffffff
setenv initrd_high 0xffffffff
test -n "${BOOT_ORDER}" || setenv BOOT_ORDER "A B"
test -n "${BOOT_A_LEFT}" || setenv BOOT_A_LEFT 3
test -n "${BOOT_B_LEFT}" || setenv BOOT_B_LEFT 3
for slot in ${BOOT_ORDER}; do
    setenv bootpart
    setenv rootpart
    if test "${slot}" = A; then
        if test ${BOOT_A_LEFT} -gt 0; then
            setexpr BOOT_A_LEFT ${BOOT_A_LEFT} - 1
            setenv bootpart 7
            setenv rootpart 2
        fi
    fi
    if test "${slot}" = B; then
        if test ${BOOT_B_LEFT} -gt 0; then
            setexpr BOOT_B_LEFT ${BOOT_B_LEFT} - 1
            setenv bootpart 8
            setenv rootpart 3
        fi
    fi
    if test -n "${bootpart}"; then
        if saveenv; then
            echo "Booting slot ${slot}: boot partition ${bootpart}, rootfs partition ${rootpart}"
            setenv bootargs "console=ttyAMA0,115200 root=/dev/mmcblk0p${rootpart} rootfstype=ext4 rw rootwait net.ifnames=0 rauc.slot=${slot} panic=10"
            if ext4load mmc 0:${bootpart} ${kernel_addr_r} /zImage; then
                if ext4load mmc 0:${bootpart} ${fdt_addr_r} /bcm2708-rpi-b-plus.dtb; then
                    if ext4load mmc 0:${bootpart} ${ramdisk_addr_r} /uInitrd; then
                        bootz ${kernel_addr_r} ${ramdisk_addr_r} ${fdt_addr_r}
                    fi
                fi
            fi
        fi
        echo "Slot ${slot} failed to load; trying the next slot"
    fi
done
# Fail closed when both slots are exhausted. UART recovery required.
echo "No bootable slot. Recover BOOT_ORDER and BOOT_x_LEFT via UART."
wdt stop
