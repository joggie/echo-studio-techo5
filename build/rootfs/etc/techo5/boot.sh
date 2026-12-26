#!/bin/busybox.static sh
# Bring the Echo Studio (octave) up from its persistent rootfs slot on userdata.
# Run once by busybox init as sysinit. The initramfs mounted the store to choose
# this slot and switch_root'd; this script mounts userdata/the store again, loads
# the unit's Wi-Fi from the store, starts the console and lets techo5-run start echod.
BB=/bin/busybox.static
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
export HOME=/root
STOREDIR=/data/techo5-store
S=/store/techo5
DATA=/dev/mmcblk0p16
exec > /dev/kmsg 2>&1
say() { echo "octave boot: $*"; }

$BB mount -t proc proc /proc 2>/dev/null
$BB mount -t sysfs sysfs /sys 2>/dev/null
for k in protected_symlinks:1 protected_hardlinks:1 protected_fifos:2 protected_regular:2; do
	f=/proc/sys/fs/${k%%:*}
	[ -w "$f" ] && echo "${k##*:}" > "$f" 2>/dev/null
done
$BB mkdir -p /dev/pts /dev/shm /tmp /data /store /run /run/techo5 /var/log /var/tmp
[ -c /dev/null ] || $BB mknod -m 666 /dev/null c 1 3
[ -c /dev/console ] || $BB mknod -m 600 /dev/console c 5 1
[ -c /dev/kmsg ] || $BB mknod -m 600 /dev/kmsg c 1 11
[ -c /dev/watchdog ] || $BB mknod -m 600 /dev/watchdog c 10 130
[ -b /dev/mmcblk0p16 ] || $BB mknod -m 600 /dev/mmcblk0p16 b 179 16
# The initramfs watchdog feeder chrooted into this slot before switch_root and keeps
# feeding /dev/watchdog from here; do not open the (single-open) device a second time.
$BB mount -t devpts devpts /dev/pts 2>/dev/null
$BB mount -t tmpfs -o size=1m,mode=1777 tmpfs /dev/shm 2>/dev/null
# The ramdisk wrote the slot into /run/techo5/slot before switch_root; keep it across the tmpfs.
SLOT=$($BB cat /run/techo5/slot 2>/dev/null)
$BB mount -t tmpfs -o mode=0755 tmpfs /run 2>/dev/null
$BB chown 0:0 /run 2>/dev/null
$BB chmod 755 /run /run/techo5 2>/dev/null
$BB mkdir -p /run/techo5
$BB chmod 700 /run/techo5
[ -n "$SLOT" ] && echo "$SLOT" > /run/techo5/slot
$BB mount -t tmpfs -o size=32m,mode=1777 tmpfs /tmp 2>/dev/null
$BB mount -t tmpfs -o mode=0755 tmpfs /var/log 2>/dev/null
$BB mount -t tmpfs -o size=16m,mode=1777 tmpfs /var/tmp 2>/dev/null
[ -s /etc/hostname ] && $BB hostname -F /etc/hostname
$BB --install -s 2>/dev/null
[ -e /sbin/mdev ] || $BB ln -sfn $BB /sbin/mdev
$BB mdev -s 2>/dev/null
echo 0 > /sys/module/printk/parameters/disable_uart 2>/dev/null
echo 7 4 1 7 > /proc/sys/kernel/printk 2>/dev/null

say "slot ${SLOT:-unknown} release $($BB cat /etc/techo5-release 2>/dev/null)"

# --- userdata and the store on it.
$BB mkdir -p /data
if $BB grep -q " /data " /proc/mounts; then
	say "userdata already mounted"
elif { $BB mount -t ext4 -o noatime,commit=60 $DATA /data 2>/tmp/data.err ||
	$BB mount -t ext4 -o noatime $DATA /data 2>/tmp/data.err; }; then
	say "userdata mounted"
else
	say "userdata would not mount: $($BB cat /tmp/data.err 2>/dev/null)"
fi
$BB mkdir -p /data/techo5-linux /data/misc/echolocal /data/misc/echolocal/models 2>/dev/null
for d in /data/techo5-linux /data/misc/echolocal; do
	[ -L "$d" ] || $BB chmod 700 "$d" 2>/dev/null
done
for p in /data/techo5-linux/*.log*; do
	[ -L "$p" ] && $BB rm -f "$p"
	[ -e "$p" ] && [ ! -L "$p" ] && $BB chmod 600 "$p" 2>/dev/null
done
[ ! -L $STOREDIR ] && $BB chmod 700 $STOREDIR 2>/dev/null
$BB grep -q " /store " /proc/mounts || $BB mount --bind $STOREDIR /store 2>/dev/null || true
lock_store() {
	local p
	for p in $S/slots/*.state; do
		[ -L "$p" ] && $BB rm -f "$p"
	done
	[ ! -L /store ] && $BB chmod go-w /store 2>/dev/null
	[ ! -L $S ] && $BB chmod 700 $S 2>/dev/null
	for p in /store $S $S/slots $S/slots/a $S/slots/b $S/modules $S/modules/* \
		$S/firmware $S/firmware/* $S/.techo5-store $S/active $S/slots/*.state $S/tries; do
		[ -e "$p" ] && [ ! -L "$p" ] && $BB chmod go-w "$p" 2>/dev/null
	done
}
lock_store
say "store $([ -e $S/.techo5-store ] && echo mounted || echo unavailable)"

# Timezone files live on userdata; /etc/localtime and /etc/timezone are symlinks to them.
if [ -d /data/misc/echolocal ]; then
	if [ ! -e /data/misc/echolocal/localtime ] || [ ! -e /data/misc/echolocal/timezone ]; then
		$BB rm -f /data/misc/echolocal/timezone /data/misc/echolocal/timezone-set-here
		echo UTC > /data/misc/echolocal/timezone
		$BB ln -sfn /usr/share/zoneinfo/UTC /data/misc/echolocal/localtime
	fi
fi

# Wake-word models shipped in the rootfs are copied once to persistent userdata.
if [ -d /usr/share/techo5/models ] && [ -d /data/misc/echolocal/models ]; then
	n=0
	for f in /usr/share/techo5/models/*; do
		[ -e "$f" ] || continue
		wbase=${f##*/}
		[ -e "/data/misc/echolocal/models/${wbase%.*}.removed" ] && continue
		[ -e "/data/misc/echolocal/models/$wbase" ] && continue
		$BB cp "$f" "/data/misc/echolocal/models/$wbase" && n=$((n + 1))
	done
	[ $n -gt 0 ] && say "wake word models: $n files added from the image"
fi

# --- USB ACM console (0e8d:2000 matches the host plugdev/uaccess rule; iProduct names it).
g=/sys/class/android_usb/android0
if [ -d $g ]; then
	echo 1 > /sys/devices/platform/mt_usb/cmode 2>/dev/null
	echo 0 > $g/enable 2>/dev/null
	echo 0E8D > $g/idVendor 2>/dev/null
	echo 2000 > $g/idProduct 2>/dev/null
	echo "TECHO5" > $g/iManufacturer 2>/dev/null
	echo "Echo Studio Linux" > $g/iProduct 2>/dev/null
	sn=$($BB sed -n 's/.*androidboot.serialno=\([^ ]*\).*/\1/p' /proc/cmdline)
	[ -n "$sn" ] && echo "$sn" > $g/iSerial 2>/dev/null
	echo 1 > $g/f_acm/instances 2>/dev/null
	echo acm > $g/functions 2>/dev/null
	echo 02 > $g/bDeviceClass 2>/dev/null
	echo 1 > $g/enable 2>/dev/null
	i=0
	while [ $i -lt 20 ] && [ ! -e /dev/ttyGS0 ]; do $BB mdev -s 2>/dev/null; $BB sleep 0.25; i=$((i + 1)); done
	[ -e /dev/ttyGS0 ] || $BB mknod -m 600 /dev/ttyGS0 c 246 0 2>/dev/null
	say "usb console $([ -e /dev/ttyGS0 ] && echo up || echo missing)"
fi

$BB ip link set lo up 2>/dev/null
/usr/local/sbin/techo5-firewall > /dev/null 2>&1 || true

# --- Wi-Fi in the background: busybox init waits for this sysinit script, so loading the
# unit's modules from the store and joining the saved network must not hold up the USB
# console or echod. The daemon comes up offline and reconnects when the lease arrives.
(
	FW=$S/firmware
	MODS=$S/modules
	if [ -e $MODS/wlan_mt76x8_sdio.ko ]; then
		echo /sbin/mdev > /proc/sys/kernel/hotplug 2>/dev/null
		[ -L /lib/firmware ] || { $BB rm -rf /lib/firmware; $BB mkdir -p /lib; $BB ln -sfn $FW /lib/firmware; }
		[ -L /etc/firmware ] || { $BB rm -rf /etc/firmware; $BB mkdir -p /etc; $BB ln -sfn $FW /etc/firmware; }
		$BB mkdir -p /system/vendor 2>/dev/null
		[ -L /system/vendor/firmware ] || $BB ln -sfn $FW /system/vendor/firmware
		[ -e /vendor/firmware ] || $BB ln -sfn /system/vendor /vendor 2>/dev/null
		for m in wlan_mt76x8_sdio_prealloc wlan_mt76x8_sdio; do
			[ -e $MODS/$m.ko ] || continue
			$BB grep -q "^$m " /proc/modules && continue
			$BB insmod $MODS/$m.ko 2>/run/techo5/insmod.err || say "insmod $m: $($BB cat /run/techo5/insmod.err)"
		done
		i=0
		while [ $i -lt 30 ] && [ ! -e /sys/class/net/wlan0 ]; do $BB sleep 1; i=$((i + 1)); done
		say "wlan0 $([ -e /sys/class/net/wlan0 ] && echo up || echo missing) after ${i}s"
		if [ -e /sys/class/net/wlan0 ]; then
			/usr/local/sbin/techo5-wlan-mac > /dev/null 2>&1 || true
			IP=$(/usr/local/sbin/techo5-net 2>/run/techo5/net.err)
			echo "${IP:-}" > /run/techo5/ip 2>/dev/null
			say "address ${IP:-none}"
			[ -n "$IP" ] || say "network: $($BB tr '\n' ' ' < /run/techo5/net.err | $BB head -c 300)"
		fi
	else
		say "no Wi-Fi driver in $MODS: no Wi-Fi"
	fi
) &

# --- Everything the daemon needs is there: techo5-run waits for this marker.
$BB touch /run/techo5/ready
say "ready at $($BB date)"

# --- Healthy boot: commit the rootfs slot and reset its try count once echod stays up.
(
	$BB sleep 60
	healthy=
	n=0
	while [ $n -lt 5 ]; do
		p1=$($BB pidof echod)
		$BB sleep 30
		p2=$($BB pidof echod)
		if [ -n "$p1" ] && [ "$p1" = "$p2" ]; then healthy=1; break; fi
		n=$((n + 1))
	done
	if [ -n "$healthy" ]; then
		/usr/local/sbin/slotctl commit > /dev/kmsg 2>&1
		echo "0 healthy" > $S/tries.tmp && $BB mv -f $S/tries.tmp $S/tries
		$BB sync
		say "healthy; slot committed, try count reset"
	else
		say "daemon did not stay up; this boot counts as a failed try"
	fi
) &
