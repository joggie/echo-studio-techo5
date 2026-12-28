#!/bin/busybox.static sh
# TECHO5 Echo Studio (octave) initramfs /init: mount the store on userdata, adopt the
# unit's Wi-Fi and firmware, then switch_root into the active rootfs slot. Progress is
# appended to /data/techo5-linux/first-boot.log and the kernel log. It adopts the
# unit's Wi-Fi modules/firmware into the store, then switch_roots into the active
# rootfs slot. With no store/slot, too many failed tries, or a rescue marker, it
# stays up as the rescue environment (USB ACM root shell, Wi-Fi with the saved
# network, userdata tools).
BB=/bin/busybox.static
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
export HOME=/root

$BB mount -t proc proc /proc
$BB mount -o remount,hidepid=2 /proc 2>/dev/null
$BB mount -t sysfs sysfs /sys
[ -w /proc/sys/kernel/dmesg_restrict ] && echo 1 > /proc/sys/kernel/dmesg_restrict 2>/dev/null
[ -w /proc/sys/kernel/kptr_restrict ] && echo 1 > /proc/sys/kernel/kptr_restrict 2>/dev/null
$BB mount -t tmpfs -o mode=0755 tmpfs /dev
$BB mkdir -p /dev/pts /dev/shm /run /tmp /data /store /newroot
$BB mknod -m 600 /dev/console c 5 1
$BB mknod -m 666 /dev/null c 1 3
$BB mknod -m 600 /dev/kmsg c 1 11
$BB mknod -m 600 /dev/watchdog c 10 130
$BB mknod -m 600 /dev/mmcblk0p8 b 179 8
$BB mknod -m 600 /dev/mmcblk0p16 b 179 16
$BB mount -t devpts devpts /dev/pts
$BB mount -t tmpfs -o size=1m,mode=1777 tmpfs /dev/shm
$BB mount -t tmpfs -o mode=0755 tmpfs /run
$BB chown 0:0 /run 2>/dev/null
$BB chmod 755 /run
$BB mount -t tmpfs -o size=32m,mode=1777 tmpfs /tmp
$BB mdev -s 2>/dev/null
echo 7 4 1 7 > /proc/sys/kernel/printk 2>/dev/null
exec > /dev/kmsg 2>&1
say() { echo "techo5-octave-init: $*"; [ -d /data/techo5-linux ] && echo "$*" >> /data/techo5-linux/first-boot.log 2>/dev/null; }

# Keep the MTK watchdog fed from the first seconds (it resets after ~5 s). Before switch_root
# this shell re-roots itself into the chosen rootfs slot, so it keeps sleeping with the new
# root's busybox and keeps feeding the same open /dev/watchdog fd across the switch.
(
	exec 3>/dev/watchdog 2>/dev/null || exit 0
	while [ ! -e /feeder-switch ]; do
		printf '\0' >&3 2>/dev/null
		$BB sleep 1
	done
	i=0
	while [ ! -x /newroot/bin/busybox.static ] && [ $i -lt 50 ]; do
		printf '\0' >&3 2>/dev/null
		$BB sleep 0.1
		i=$((i + 1))
	done
	exec $BB chroot /newroot /bin/busybox.static sh -c '
		while true; do
			printf "\0" >&3 2>/dev/null
			[ -e /run/techo5/feeder-up ] || echo 1 > /run/techo5/feeder-up 2>/dev/null
			/bin/busybox.static sleep 1
		done'
) &

# Wait for eMMC userdata to probe, then mount Fire OS's ext4 userdata read-write beside it.
i=0
while [ $i -lt 40 ] && [ ! -e /sys/class/block/mmcblk0p16 ]; do $BB sleep 0.25; i=$((i + 1)); done
[ -b /dev/mmcblk0p16 ] || $BB mknod -m 600 /dev/mmcblk0p16 b 179 16 2>/dev/null
STOREDIR=/data/techo5-store
S=$STOREDIR/techo5
TRIES_MAX=5
DATA_UP=
if { $BB mount -t ext4 -o noatime,commit=60 /dev/mmcblk0p16 /data 2>/tmp/data.err ||
	$BB mount -t ext4 -o noatime /dev/mmcblk0p16 /data 2>/tmp/data.err; }; then
	DATA_UP=1
	$BB mkdir -p /data/techo5-linux
	say "userdata mounted"
else
	say "userdata would not mount: $($BB cat /tmp/data.err 2>/dev/null)"
fi

cat > /sbin/techo5-retry <<'EOR'
#!/bin/busybox.static sh
echo "0 retry" > /data/techo5-store/techo5/tries
/bin/busybox.static sync
echo "try count cleared; reboot to try the slots again"
EOR
$BB chmod 755 /sbin/techo5-retry

# adopt: copy the ramdisk's modules/firmware into the store (only what differs), so the
# rootfs slot can load the unit's Wi-Fi without carrying Amazon's binaries itself.
adopt() {
	local f d n=0
	$BB mkdir -p $S/modules $S/firmware || return 1
	for f in /lib/modules/techo5/*.ko /lib/firmware/*; do
		[ -f "$f" ] || continue
		case "$f" in
		/lib/modules/*) d=$S/modules ;;
		*) d=$S/firmware ;;
		esac
		$BB cmp -s "$f" "$d/${f##*/}" && continue
		$BB cp "$f" "$d/${f##*/}.tmp" && $BB mv -f "$d/${f##*/}.tmp" "$d/${f##*/}" && n=$((n + 1))
	done
	[ $n -gt 0 ] && { $BB sync; say "adopted $n module/firmware files into the store"; }
	return 0
}

boot_slot() {
	say "STEP boot_slot DATA_UP=$DATA_UP store=$([ -e $S/.techo5-store ] && echo yes || echo no) rescue=$([ -e $S/rescue ] && echo yes || echo no)"
	[ -n "$DATA_UP" ] || return 1
	[ -e $S/.techo5-store ] || { say "no store on userdata ($S)"; return 1; }
	if [ -e $S/rescue ]; then
		$BB rm -f $S/rescue
		$BB sync
		say "rescue marker found: staying in the ramdisk this boot"
		return 1
	fi
	local tries slot root f
	local rawtries
	rawtries=$($BB cat $S/tries 2>/dev/null)
	tries=$($BB sed -n '1s/^\([0-9][0-9]*\).*/\1/p' $S/tries 2>/dev/null)
	tries=${tries:-0}
	say "STEP rawtries='$rawtries' tries='$tries'"
	if [ "$tries" -ge $TRIES_MAX ]; then
		say "$tries unhealthy boot(s) in a row: staying in rescue (techo5-retry tries the slots again)"
		return 1
	fi
	echo "$((tries + 1))" > $S/tries.tmp; say "STEP wrote tries.tmp rc=$? val=$(cat $S/tries.tmp 2>&1)"
	$BB mv -f $S/tries.tmp $S/tries; say "STEP mv tries rc=$? now=$(cat $S/tries 2>&1)"
	$BB sync
	slot=$(STORE=$S /usr/local/sbin/slotctl next 2>/tmp/slotctl.err)
	say "STEP slotctl slot='$slot' err='$($BB cat /tmp/slotctl.err 2>/dev/null)'"
	say "boot try $((tries + 1)) of $TRIES_MAX; slotctl: $($BB tr '\n' ' ' < /tmp/slotctl.err)-> ${slot:-none}"
	[ -n "$slot" ] || return 1
	root=$S/slots/$slot
	for f in sbin/init bin/busybox.static etc/techo5/boot.sh usr/local/bin/echod; do
		[ -e $root/$f ] || { say "slot $slot has no /$f"; return 1; }
	done
	say "STEP root=$root"
	adopt || { say "the store will not take the modules"; return 1; }
	say "STEP adopt done"
	$BB mkdir -p /newroot
	$BB mount --bind $root /newroot || { say "bind of slot $slot failed"; return 1; }
	say "STEP bind done"
	$BB mkdir -p /newroot/run/techo5 /newroot/data /newroot/store /newroot/dev/pts /newroot/sys /newroot/proc
	echo "$slot" > /newroot/run/techo5/slot
	$BB rm -f /newroot/run/techo5/feeder-up
	: > /feeder-switch
	say "STEP feeder-switch armed"
	i=0
	while [ ! -e /newroot/run/techo5/feeder-up ] && [ $i -lt 30 ]; do $BB sleep 0.1; i=$((i + 1)); done
	say "STEP feeder wait done i=$i up=$([ -e /newroot/run/techo5/feeder-up ] && echo yes || echo no)"
	say "switching into slot $slot ($($BB cat $root/etc/techo5-release 2>/dev/null)); watchdog feeder re-rooted: $([ -e /newroot/run/techo5/feeder-up ] && echo yes || echo no)"
	$BB sync
	say "STEP sync1 done"
	$BB umount /store 2>/dev/null; say "STEP umount store rc=$?"
	$BB umount /data 2>/dev/null; say "STEP umount data rc=$?"
	# Move kernel filesystems into the new root; /dev/pts first so moving /dev takes it along.
	for m in dev/pts dev sys proc; do
		$BB mkdir -p /newroot/$m 2>/dev/null
		$BB mount --move /$m /newroot/$m 2>/dev/null; say "STEP move $m rc=$?"
	done
	say "STEP before switch_root devroot=$(stat -c %d /) devnew=$(stat -c %d /newroot) initreg=$([ -f /init ] && echo yes || echo no)"
	exec $BB switch_root /newroot /sbin/init
	say "switch_root failed"
	return 1
}

FORCE_RESCUE=
case " $($BB cat /proc/cmdline 2>/dev/null) " in
*" techo5.rescue=1 "*) FORCE_RESCUE=1; say "techo5.rescue=1 on the command line: staying in rescue" ;;
esac
[ -n "$FORCE_RESCUE" ] || boot_slot
say "rescue mode: no slot booted"

# SSH in rescue uses the same userdata keys and host key as a slot boot. No key, no server.
rescue_ssh() {
	pidof dropbear > /dev/null && return 0
	local keys=/data/misc/echolocal/ssh hostkeys=/data/techo5-linux/dropbear
	[ -s $keys/authorized_keys ] || keys=/data/techo5-linux/ssh
	[ -x /usr/sbin/dropbear ] && [ -s $keys/authorized_keys ] || return 0
	$BB mkdir -p $hostkeys /root
	$BB chmod 700 $hostkeys /root
	[ -s $hostkeys/dropbear_ed25519_host_key ] || [ ! -s /data/techo5-linux/ssh/dropbear_ed25519_host_key ] ||
		$BB cp /data/techo5-linux/ssh/dropbear_ed25519_host_key $hostkeys/
	[ -s $hostkeys/dropbear_ed25519_host_key ] ||
		/usr/bin/dropbearkey -t ed25519 -f $hostkeys/dropbear_ed25519_host_key > /dev/null 2>&1
	$BB ln -sfn $keys /root/.ssh
	[ -s /data/techo5-linux/dropbear.log ] || (umask 077; : > /data/techo5-linux/dropbear.log)
	/usr/sbin/dropbear -s -p 22 -r $hostkeys/dropbear_ed25519_host_key >> /data/techo5-linux/dropbear.log 2>&1 &&
		say "rescue ssh on port 22"
}

for t in slotctl wifi-set to-twrp techo5-net; do $BB ln -sfn /usr/local/sbin/$t /usr/sbin/$t; done
/usr/local/sbin/techo5-firewall > /dev/null 2>&1 && say "firewall up" || say "firewall not applied"
rescue_ssh

usb_console() {
	local g=/sys/class/android_usb/android0 i sn
	[ -d "$g" ] || { say "no android_usb gadget in sysfs"; return 1; }
	echo 1 > /sys/devices/platform/mt_usb/cmode 2>/dev/null
	echo 0 > $g/enable 2>/dev/null
	echo 0E8D > $g/idVendor 2>/dev/null
	echo 2000 > $g/idProduct 2>/dev/null
	echo "TECHO5" > $g/iManufacturer 2>/dev/null
	echo "Echo Studio Linux rescue" > $g/iProduct 2>/dev/null
	sn=$($BB sed -n 's/.*androidboot.serialno=\([^ ]*\).*/\1/p' /proc/cmdline)
	[ -n "$sn" ] && echo "$sn" > $g/iSerial 2>/dev/null
	echo 1 > $g/f_acm/instances 2>/dev/null
	echo acm > $g/functions 2>/dev/null
	echo 02 > $g/bDeviceClass 2>/dev/null
	echo 1 > $g/enable 2>/dev/null
	i=0
	while [ $i -lt 20 ] && [ ! -e /dev/ttyGS0 ]; do $BB mdev -s 2>/dev/null; $BB sleep 0.25; i=$((i + 1)); done
	[ -e /dev/ttyGS0 ] || $BB mknod -m 600 /dev/ttyGS0 c 246 0 2>/dev/null
	[ -e /dev/ttyGS0 ] || { say "no /dev/ttyGS0"; return 1; }
	return 0
}
if usb_console; then
	(
		while true; do
			$BB setsid $BB sh -c "exec $BB sh -l < /dev/ttyGS0 > /dev/ttyGS0 2>&1"
			$BB sleep 2
		done
	) &
	say "root shell on /dev/ttyGS0"
fi

if [ -n "$DATA_UP" ]; then
	echo /sbin/mdev > /proc/sys/kernel/hotplug 2>/dev/null
	$BB insmod /lib/modules/techo5/wlan_mt76x8_sdio_prealloc.ko 2>/tmp/insmod.err || true
	$BB insmod /lib/modules/techo5/wlan_mt76x8_sdio.ko 2>/tmp/insmod.err || say "rescue insmod: $($BB cat /tmp/insmod.err)"
	i=0
	while [ $i -lt 20 ] && [ ! -e /sys/class/net/wlan0 ]; do $BB sleep 1; i=$((i + 1)); done
	if [ -e /sys/class/net/wlan0 ]; then
		/usr/local/sbin/techo5-wlan-mac > /dev/null 2>&1 || true
		IP=$(/usr/local/sbin/techo5-net 2>/tmp/net.err)
		say "rescue address ${IP:-none}"
	else
		say "rescue wlan0 missing"
	fi
fi
say "rescue ready: USB console${IP:+ at $IP}; /sbin/techo5-retry clears tries"
while true; do $BB sleep 30; done
