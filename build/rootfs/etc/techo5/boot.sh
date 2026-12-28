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
$BB mount -o remount,hidepid=2 /proc 2>/dev/null
$BB mount -t sysfs sysfs /sys 2>/dev/null
# The slot directory is the root; other users must be able to traverse it.
$BB chmod 755 / 2>/dev/null
for k in protected_symlinks:1 protected_hardlinks:1 protected_fifos:2 protected_regular:2; do
	f=/proc/sys/fs/${k%%:*}
	[ -w "$f" ] && echo "${k##*:}" > "$f" 2>/dev/null
done
[ -w /proc/sys/kernel/dmesg_restrict ] && echo 1 > /proc/sys/kernel/dmesg_restrict 2>/dev/null
[ -w /proc/sys/kernel/kptr_restrict ] && echo 1 > /proc/sys/kernel/kptr_restrict 2>/dev/null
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
# SSH sessions use dropbear's PATH, which has no /usr/local; link the unit tools where it looks.
for t in slotctl wifi-set to-twrp techo5-net; do $BB ln -sfn /usr/local/sbin/$t /usr/sbin/$t; done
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
		$S/firmware $S/firmware/* $S/vendor-wake $S/vendor-wake/* $S/vendor-wake.on \
		$S/.techo5-store $S/active $S/slots/*.state $S/tries; do
		[ -e "$p" ] && [ ! -L "$p" ] && $BB chmod go-w "$p" 2>/dev/null
	done
}
lock_store
say "store $([ -e $S/.techo5-store ] && echo mounted || echo unavailable)"

# --- SSH keys and host keys live on userdata so they survive slot updates.
KEYS=/data/misc/echolocal/ssh
HOSTKEYS=/data/techo5-linux/dropbear
if [ -d /data/techo5-linux ]; then
	$BB mkdir -p $KEYS $HOSTKEYS
	for p in $KEYS $HOSTKEYS; do
		[ ! -L "$p" ] && $BB chmod 700 "$p" 2>/dev/null
	done
	if [ -e "$KEYS/authorized_keys" ] && [ ! -L "$KEYS/authorized_keys" ]; then
		$BB chmod 600 "$KEYS/authorized_keys" 2>/dev/null
	fi
	$BB chmod 700 /root 2>/dev/null
	[ -L /root/.ssh ] || $BB rm -rf /root/.ssh
	$BB ln -sfn $KEYS /root/.ssh
	[ -L /etc/dropbear ] || $BB rm -rf /etc/dropbear
	$BB ln -sfn $HOSTKEYS /etc/dropbear
	OLD=/data/techo5-linux/ssh
	if [ -s $OLD/authorized_keys ] && [ ! -L $OLD/authorized_keys ] && [ ! -e $KEYS/authorized_keys ] && [ ! -L $KEYS/authorized_keys ]; then
		$BB cp $OLD/authorized_keys $KEYS/authorized_keys
		[ ! -L $KEYS/authorized_keys ] && $BB chmod 600 $KEYS/authorized_keys
		[ -s $OLD/dropbear_ed25519_host_key ] && [ ! -e $HOSTKEYS/dropbear_ed25519_host_key ] &&
			$BB cp $OLD/dropbear_ed25519_host_key $HOSTKEYS/dropbear_ed25519_host_key
		$BB mv $OLD $OLD.migrated
		$BB sync
		say "ssh keys moved to $KEYS"
	fi
fi

# --- Adopt the unit's own audio tuning files. These are vendor coefficients and are never shipped
# in the rootfs; echod's five-driver chain reads them from the store.
adopt_audio() {
	A=$S/audio-algorithms
	[ -e "$A/AFE.cfg" ] && [ -e "$A/UserEQ.cfg" ] && return 0
	[ -b /dev/mmcblk0p13 ] || $BB mknod -m 600 /dev/mmcblk0p13 b 179 13 2>/dev/null
	$BB mkdir -p /mnt/system
	if $BB mount -t ext4 -o ro /dev/mmcblk0p13 /mnt/system 2>/dev/null; then
		SRC=/mnt/system/system/vendor/etc/audio-algorithms
		if [ -d "$SRC" ]; then
			$BB mkdir -p "$A"
			$BB cp -f "$SRC"/* "$A"/ 2>/dev/null
			[ -f /mnt/system/system/vendor/etc/quantum/asp.cfg ] && $BB cp -f /mnt/system/system/vendor/etc/quantum/asp.cfg "$A"/asp.cfg 2>/dev/null
			$BB chmod 600 "$A"/* 2>/dev/null
			say "adopted audio tuning files into the store"
		fi
		$BB umount /mnt/system
	fi
}
adopt_audio

# --- Adopt Amazon's btmtksdio driver and Bluetooth firmware from the unit's own system_a.
adopt_bt() {
	[ -e "$S/modules/btmtksdio.ko" ] && return 0
	[ -b /dev/mmcblk0p13 ] || $BB mknod -m 600 /dev/mmcblk0p13 b 179 13 2>/dev/null
	$BB mkdir -p /mnt/system $S/modules $S/firmware
	if $BB mount -t ext4 -o ro /dev/mmcblk0p13 /mnt/system 2>/dev/null; then
		$BB cp -f /mnt/system/system/lib/modules/btmtksdio.ko "$S/modules/" 2>/dev/null
		$BB cp -f /mnt/system/system/vendor/firmware/* "$S/firmware/" 2>/dev/null
		$BB chmod 600 "$S/modules/btmtksdio.ko" "$S/firmware"/* 2>/dev/null
		$BB umount /mnt/system
		[ -e "$S/modules/btmtksdio.ko" ] && say "adopted btmtksdio and Bluetooth firmware into the store"
	fi
}
adopt_bt

# --- Keep a store copy of Amazon's wake-word engine current after a Fire OS change, if one was adopted.
adopt_vendor_wake() {
	[ -e "$S/vendor-wake.on" ] || return 0
	[ -x /usr/local/sbin/techo5-vendor-wake-adopt ] || return 0
	loc=
	if [ -r "$S/vendor-wake/want" ] && [ ! -L "$S/vendor-wake/want" ]; then
		loc=$($BB sed 's/[[:space:]]//g; /^$/d' "$S/vendor-wake/want" 2>/dev/null | $BB tr '\n' ',' | $BB sed 's/,$//')
	fi
	rc=0
	out=$($BB timeout -s KILL 120 /usr/local/sbin/techo5-vendor-wake-adopt ${loc:+--locales "$loc"} 2>&1) || rc=$?
	out=$(printf '%s' "$out" | $BB tr '\n' ' ')
	if [ $rc -eq 0 ]; then
		$BB sync
		say "vendor-wake: ${out:-ok}"
	else
		say "vendor-wake: adopt failed (rc=$rc): $out"
	fi
}
adopt_vendor_wake

# --- Users and groups for the system bus and the streaming receivers. The packages' install scripts
# would make these; we unpack packages without running scripts. A bus policy naming a missing user is
# dropped as the bus loads it, so this has to happen before echod starts.
$BB grep -q '^messagebus:' /etc/group || echo 'messagebus:x:101:messagebus' >> /etc/group
$BB grep -q '^messagebus:' /etc/passwd || echo 'messagebus:x:100:101:messagebus:/run/dbus:/sbin/nologin' >> /etc/passwd
$BB grep -q '^bluealsa:' /etc/passwd || echo 'bluealsa:x:120:18:bluealsa:/var/lib/bluealsa:/sbin/nologin' >> /etc/passwd
$BB grep -q '^avahi:' /etc/group || echo 'avahi:x:86:' >> /etc/group
$BB grep -q '^avahi:' /etc/passwd || echo 'avahi:x:86:86:avahi:/var/lib/avahi:/sbin/nologin' >> /etc/passwd
$BB grep -q '^streaming:' /etc/group || echo 'streaming:x:88:' >> /etc/group
$BB grep -q '^streaming:' /etc/passwd || echo 'streaming:x:88:88:streaming:/var/empty:/sbin/nologin' >> /etc/passwd
$BB grep -q '^inet:' /etc/group || echo 'inet:x:3003:' >> /etc/group
for u in avahi streaming; do
	$BB grep -Eq "^inet:.*[:,]$u(,|$)" /etc/group || $BB sed -i -E "/^inet:/{s/:$/:$u/;t;s/$/,$u/}" /etc/group
done
$BB mkdir -p /run/dbus /run/techo5-streaming /var/empty /var/lib/avahi /var/lib/bluealsa /usr/var/lib/bluealsa 2>/dev/null
$BB chown 86:86 /var/lib/avahi 2>/dev/null || true
$BB chown 120:18 /var/lib/bluealsa /usr/var/lib/bluealsa 2>/dev/null || true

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

# --- Bluetooth's radio, after Wi-Fi because the two share the chip. Amazon's btmtksdio makes
# /dev/stpbt (raw H4); our 4.4.22+ modules turn it into /dev/vhci/hci0 through btbridge, then
# techo5-bt brings up BlueZ and bluez-alsa. echod picks them up whenever they arrive.
(
	i=0
	while [ $i -lt 30 ] && [ ! -e /sys/class/net/wlan0 ]; do $BB sleep 1; i=$((i + 1)); done
	if [ -e $S/modules/btmtksdio.ko ] && [ -e /sys/class/net/wlan0 ]; then
		echo /sbin/mdev > /proc/sys/kernel/hotplug 2>/dev/null
		$BB grep -q '^btmtksdio ' /proc/modules || $BB insmod $S/modules/btmtksdio.ko 2>/run/techo5/insmod.err || say "insmod btmtksdio: $($BB cat /run/techo5/insmod.err 2>/dev/null)"
		i=0
		while [ $i -lt 15 ] && [ ! -e /dev/stpbt ]; do $BB mdev -s 2>/dev/null; $BB sleep 1; i=$((i + 1)); done
		say "bluetooth radio $([ -e /dev/stpbt ] && echo up || echo missing)"
		if [ -e /dev/stpbt ]; then
			for m in cmac bluetooth hci_vhci; do
				[ -e /usr/lib/techo5/modules/$m.ko ] || { say "bluetooth: $m.ko missing"; continue; }
				$BB insmod /usr/lib/techo5/modules/$m.ko 2>/run/techo5/insmod.err || say "bluetooth: $m.ko did not load: $($BB cat /run/techo5/insmod.err 2>/dev/null)"
			done
			$BB mdev -s 2>/dev/null
			if [ -e /dev/vhci ]; then
				/usr/local/sbin/techo5-bt > /dev/null 2>&1 &
				i=0
				while [ $i -lt 20 ] && [ ! -d /sys/class/bluetooth/hci0 ]; do $BB sleep 1; i=$((i + 1)); done
				say "bluetooth hci0 $([ -d /sys/class/bluetooth/hci0 ] && echo up || echo missing)"
			fi
		fi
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
