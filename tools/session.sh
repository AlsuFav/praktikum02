# Run in Bash or zsh using source tools/session.sh
export PATH="$HOME/yandex-cloud/bin:/opt/homebrew/bin:/usr/bin:/usr/local/bin:$PATH"

folio_session() {
    local cloud_id folder_id folder_result token folder_name cmd
    for cmd in yc terraform docker python3; do
        command -v "$cmd" >/dev/null || { echo "Не найдена команда $cmd" >&2; return 1; }
    done
    cloud_id=$(yc config get cloud-id) || return 1
    folder_id=$(yc config get folder-id) || return 1
    if [ -z "$cloud_id" ] || [ -z "$folder_id" ]; then
        echo 'Укажите cloud-id и folder-id в профиле yc.' >&2
        return 1
    fi
    folder_result=$(yc resource-manager folder get --id "$folder_id" --format json) || return 1
    folder_name=$(printf '%s' "$folder_result" | python3 -c '
import json,sys,re
d=json.load(sys.stdin)
if d.get("cloud_id", d.get("cloudId"))!=sys.argv[1] or not re.fullmatch("vvot[0-9]{2}",d["name"]):
    sys.exit("Проверьте выбранное облако и имя учебного каталога vvotNN.")
print(d["name"])' "$cloud_id") || return 1
    token=$(yc iam create-token) || return 1
    [ -n "$token" ] || return 1
    export TF_VAR_cloud_id="$cloud_id" TF_VAR_folder_id="$folder_id"
    export TF_VAR_prefix="$folder_name" YC_TOKEN="$token"
    echo "Учебный каталог $folder_name. Префикс $folder_name. IAM-токен получен."
}
folio_session
