"""Read-only checks on the developer's machine. No third-party dependencies."""
import json
import os
import re
import subprocess
import sys
import time
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]


def cli(*args):
    return subprocess.check_output(args, cwd=ROOT, timeout=45, text=True).strip()


def output(key):
    return cli("terraform", "-chdir=deploy", "output", "-raw", key)


def get(url, authenticated=False):
    headers = {"Authorization": "Bearer " + os.environ["YC_TOKEN"]} if authenticated else {}
    with urlopen(Request(url, headers=headers), timeout=30) as r:
        return r.read()


def doctor():
    for key in ["YC_TOKEN", "TF_VAR_prefix", "TF_VAR_cloud_id", "TF_VAR_folder_id"]:
        if not os.getenv(key):
            sys.exit("Сначала выполните source tools/session.sh")
    cloud = json.loads(cli("yc", "resource-manager", "cloud", "get", os.environ["TF_VAR_cloud_id"],
                           "--format", "json"))
    if cloud["name"] != "vvot":
        sys.exit("Активное облако отличается от учебного vvot. Проверьте профиль yc.")
    print("Облако", cloud["name"], "· Каталог", os.environ["TF_VAR_prefix"])
    print("Docker Engine", cli("docker", "version", "--format", "{{.Server.Version}}"))
    print(cli("terraform", "version").splitlines()[0])
    print("Python", sys.version.split()[0])
    print("Сеанс настроен. Создание ресурсов ещё не запускалось этой командой.")


def ready():
    base = output("site")
    resources = [("Ревизия", ["container", "revision"], output("revision")),
                 ("Таймер", ["trigger"], output("timer"))]
    for title, resource, ident in resources:
        for attempt in range(20):
            info = json.loads(cli("yc", "serverless", *resource, "get", "--id", ident, "--format", "json"))
            if info.get("status") == "ACTIVE":
                print(title, "ACTIVE", flush=True)
                break
            time.sleep(5)
        else:
            sys.exit(title + " пока не активен. Проверьте состояние в консоли.")
    for route, label in [("/", "Создать конспект"), ("/lectures", "Сначала новые")]:
        for attempt in range(8):
            try:
                if label in get(base + route).decode():
                    print("HTTPS", route, "OK", flush=True)
                    break
            except (TimeoutError, URLError):
                pass
            time.sleep(5)
        else:
            sys.exit("Сайт не ответил на " + route + ". Проверьте API Gateway, ревизию и доступ к YDB.")
    print(base)


class Journal(HTMLParser):
    def __init__(self):
        super().__init__()
        self.records = {}

    def handle_starttag(self, tag, attrs):
        if tag == "article":
            pair = dict(attrs)
            self.records[pair["id"]] = pair["data-phase"]


def audit():
    base = output("site")
    bucket = output("archive")
    if not re.fullmatch("[a-z0-9-]+", bucket):
        sys.exit("Проверьте имя бакета.")
    s3 = "https://storage.yandexcloud.net/" + bucket + "/"
    listing = Journal()
    listing.feed(get(base + "/lectures").decode())
    if not listing.records:
        sys.exit("Задач ещё нет.")
    count = 0
    for ticket, phase in listing.records.items():
        if phase not in ("ready", "failed"):
            sys.exit("Остались активные задачи. Дождитесь окончания обработки.")
        if not re.fullmatch(r"[0-9]{16}-[0-9a-f]{12}", ticket):
            sys.exit("Некорректный ID.")
        query = urlencode({"prefix": "processing/" + ticket + "/"})
        if ElementTree.fromstring(get(s3 + "?" + query, True)).findall("./{*}Contents"):
            sys.exit("Очистка ещё не завершена для " + ticket + ". Повторите через минуту.")
        print(ticket, "· временных файлов нет")
        if phase == "ready":
            file = s3 + "library/" + ticket + ".pdf"
            try:
                get(file)
            except HTTPError as e:
                e.close()
                if e.code not in (401, 403, 404):
                    raise
                print("  Без авторизации HTTP", e.code)
            else:
                sys.exit("Обнаружен публичный доступ к объекту.")
            pdf = get(file, True)
            if not (pdf.startswith(b"%PDF-") and pdf == get(base + "/download?id=" + ticket)):
                sys.exit("Содержимое PDF не совпало.")
            print("  PDF из приватного бакета совпадает с файлом с сайта.")
            count += 1
    print("Проверено задач:", len(listing.records), "· PDF:", count, "· ошибок задач:", len(listing.records)-count)
    if count < 2:
        sys.exit("Для демонстрации нужны два готовых PDF.")


if __name__ == "__main__":
    try:
        if len(sys.argv) != 2 or sys.argv[1] not in ("doctor", "ready", "audit"):
            sys.exit("Варианты проверки: doctor / ready / audit")
        {"doctor": doctor, "ready": ready, "audit": audit}[sys.argv[1]]()
    except HTTPError as e:
        sys.exit(f"Проверка прервана, HTTP {e.code}. Сверьте права, IAM-токен и адрес сервиса.")
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as e:
        sys.exit(f"Проверка не завершена ({type(e).__name__}). Проверьте сессию, сеть и состояние Terraform.")
