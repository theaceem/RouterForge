#!/bin/sh
# Runs on OpenWrt, independently of the RouterForge desktop process.
R="${RF_ROOT:-}"
dir="$R/etc/routerforge-section-pauses"
lock="$R/tmp/routerforge-section-pause.lock"
umask 077
set -f

valid_name() {
    case "$1" in ''|*[!a-zA-Z0-9_]*) return 1;; esac
}
is_section() { [ "$(uci -q get "forkop.$1")" = section ]; }
no_pending() {
    pending=$(uci changes forkop) && [ -z "$pending" ]
}
lock_take() {
    # Never overlap a timer restore with a manual operation.
    mkdir "$lock" 2>/dev/null || return 1
    trap 'rmdir "$lock"' EXIT
    trap 'exit 1' HUP INT TERM
}
write_enabled() {
    if [ "$2" = missing ]; then
        if uci -q get "$1.enabled" >/dev/null; then
            uci -q delete "$1.enabled" || return 1
        fi
    else
        uci set "$1.enabled=$2" || return 1
    fi
    uci commit forkop || return 1
    current=$(uci -q get "$1.enabled") || current=missing
    [ "$current" = "$2" ]
}
apply_config() {
    "$R/etc/init.d/forkop" restart >/dev/null 2>&1 || return 1
    i=0
    until pidof sing-box >/dev/null 2>&1; do
        [ "$i" -lt 30 ] || return 1
        i=$((i + 1))
        sleep 1
    done
}
change_enabled() {
    if ! write_enabled "$1" "$2" || ! apply_config; then
        uci -q revert "$1.enabled"
        if ! write_enabled "$1" "$3" || ! apply_config; then
            echo RF_ROLLBACK_FAILED
        else
            echo RF_APPLY_FAILED
        fi
        return 1
    fi
}
read_pause() {
    IFS=' ' read -r until old < "$1" || return 1
    case "$until" in ''|*[!0-9]*) return 1;; esac
    case "$old" in missing|1|true|yes|on) ;; *) return 1;; esac
}
restore() {
    name="$1"
    file="$dir/$name"
    read_pause "$file" || return 1
    no_pending || return 1
    ref="forkop.$name"
    # If LuCI or another tool already re-enabled/deleted it, do not overwrite that change.
    if is_section "$name" && [ "$(uci -q get "$ref.enabled")" = 0 ]; then
        change_enabled "$ref" "$old" 0 || return 1
    fi
    rm -f "$file" || return 1
    echo RF_OK
}
tick() {
    # Iterate independently of the desktop and leave failed restorations queued.
    now=$(date +%s) || return 1
    failed=0
    set +f
    for file in "$dir"/*; do
        [ -f "$file" ] || continue
        name=${file##*/}
        valid_name "$name" || continue
        read_pause "$dir/$name" || continue
        [ "$until" -gt 0 ] && [ "$now" -ge "$until" ] || continue
        restore "$name" || failed=1
    done
    [ "$failed" = 0 ]
}
op="$1"
case "$op" in
    daemon)
        while :; do
            sleep 15
            if ! sh "$0" tick; then
                logger -t routerforge 'Section resume pending; will retry'
            fi
        done
        ;;
    list)
        names=$(uci -q show forkop) || exit 1
        for name in $(printf '%s\n' "$names" | sed -n 's/^forkop\.\([a-zA-Z0-9_]*\)=section$/\1/p'); do
            value=$(uci -q get "forkop.$name.enabled") || value=missing
            label=$(uci -q get "forkop.$name.label" | tr '\r\n|' '   ')
            action=$(uci -q get "forkop.$name.action" | tr '\r\n|' '   ')
            until=-
            if [ "$value" = 0 ] && [ -r "$dir/$name" ]; then read_pause "$dir/$name" || until=-; fi
            printf 'RF_SECTION|%s|%s|%s|%s|%s\n' "$name" "$label" "$action" "$value" "$until"
        done
        echo RF_OK
        ;;
    tick)
        lock_take || exit 0
        tick
        ;;
    pause|resume)
        name="$2"
        valid_name "$name" && is_section "$name" || { echo RF_NO_SECTION; exit 1; }
        lock_take || { echo RF_BUSY; exit 1; }
        no_pending || { echo RF_PENDING; exit 1; }
        if [ "$op" = resume ]; then restore "$name"; exit $?; fi
        ref="forkop.$name"
        if { [ "$(uci -q get forkop.settings.dns_detour_enabled)" = 1 ] &&
             [ "$(uci -q get forkop.settings.dns_detour_section)" = "$name" ]; } ||
           { [ "$(uci -q get forkop.settings.download_lists_via_proxy)" = 1 ] &&
             [ "$(uci -q get forkop.settings.download_lists_via_proxy_section)" = "$name" ]; }; then
            echo RF_DEPENDENT
            exit 1
        fi
        old=$(uci -q get "$ref.enabled") || old=missing
        case "$old" in missing|1|true|yes|on) ;; *) echo RF_DISABLED; exit 1;; esac
        case "$3" in
            0) until=0;;
            3600|18000) now=$(date +%s) || exit 1
                [ "$now" -ge 1700000000 ] || { echo RF_CLOCK; exit 1; }
                until=$((now + $3));;
            *) exit 1;;
        esac
        mkdir -p "$dir" || exit 1
        file="$dir/$name"
        stage=$(mktemp "$dir/.pause.XXXXXX") || exit 1
        if ! printf '%s %s\n' "$until" "$old" > "$stage" || ! mv -f "$stage" "$file"; then
            rm -f "$stage"
            exit 1
        fi
        if ! change_enabled "$ref" 0 "$old"; then
            # Preserve the record if undoing the change failed.
            [ "$(uci -q get "$ref.enabled")" = 0 ] || rm -f "$file"
            exit 1
        fi
        echo RF_OK
        ;;
    *) exit 1;;
esac
