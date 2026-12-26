"""Used only by Terraform local-exec. Build locally. Isolate Docker credentials."""
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

PROJECT = Path(__file__).resolve().parents[1]
ENDPOINT = "https://container-registry.api.cloud.yandex.net/container-registry/v1/images"


def publish(tag):
    env = os.environ.copy()
    token = env.pop("YC_TOKEN")
    subprocess.run(["docker", "build", "--platform=linux/amd64", "--provenance=false",
                    "--load", "-t", tag, "."], cwd=PROJECT, env=env, check=True)
    if not env.get("DOCKER_HOST"):
        env["DOCKER_HOST"] = subprocess.check_output(
            ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
            env=env, text=True).strip()
    env.pop("DOCKER_CONTEXT", None)
    with tempfile.TemporaryDirectory() as folder:
        env["DOCKER_CONFIG"] = folder
        credential = base64.b64encode(f"iam:{token}".encode()).decode()
        Path(folder, "config.json").write_text(json.dumps({"auths": {"cr.yandex": {"auth": credential}}}))
        for attempt in range(3):
            if attempt:
                time.sleep(5)
            if subprocess.call(["docker", "push", tag], env=env) == 0:
                return
    sys.exit("Не удалось отправить образ в реестр.")


def send(url, method="GET"):
    req = Request(url, method=method, headers={"Authorization": "Bearer " + os.environ["YC_TOKEN"]})
    with urlopen(req, timeout=40) as response:
        return json.load(response)


def empty(ident, repo):
    expected = f"{ident}/{repo}"
    params = {"registryId": ident, "pageSize": 100}
    owned = set()
    while True:
        response = send(ENDPOINT + "?" + urlencode(params))
        for item in response.get("images", []):
            if item["name"] != expected:
                sys.exit("Обнаружен посторонний репозиторий. Очистка прервана.")
            owned.add(item["id"])
        if not response.get("nextPageToken"):
            break
        params["pageToken"] = response["nextPageToken"]
    for image_id in sorted(owned):
        result = send(ENDPOINT + "/" + image_id, "DELETE")
        until = time.monotonic() + 150
        while not result.get("done") and time.monotonic() < until:
            time.sleep(2)
            result = send("https://operation.api.cloud.yandex.net/operations/" + result["id"])
        if not result.get("done") or "error" in result:
            sys.exit("Не удалось удалить образ. Повторите destroy после проверки.")


if __name__ == "__main__":
    if not os.getenv("YC_TOKEN"):
        sys.exit("Отсутствует переменная YC_TOKEN.")
    if sys.argv[1:] == ["publish"]:
        publish(os.environ["PUBLISH_IMAGE"])
    elif sys.argv[1:] == ["empty"]:
        empty(os.environ["REGISTRY_ID"], os.environ["REPO"])
    else:
        sys.exit("Режим должен быть publish или empty.")
