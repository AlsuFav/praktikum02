"""Used only by Terraform local-exec. Build locally. Isolate Docker credentials."""
import base64
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

PROJECT = Path(__file__).resolve().parents[1]
ENDPOINT = "https://container-registry.api.cloud.yandex.net/container-registry/v1/images"


def build_environment(folder):
    """Keep the CLI plugin available without using or modifying saved Docker credentials."""
    env = os.environ.copy()
    token = env.pop("YC_TOKEN")
    original_config = Path(env.get("DOCKER_CONFIG") or Path.home() / ".docker")
    if not env.get("DOCKER_HOST"):
        env["DOCKER_HOST"] = subprocess.check_output(
            ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
            env=env, text=True).strip()
    for key in ("DOCKER_CONTEXT", "BUILDX_BUILDER", "BUILDX_CONFIG", "BUILDKIT_HOST"):
        env.pop(key, None)
    env["DOCKER_CONFIG"] = str(folder)
    credential = base64.b64encode(f"iam:{token}".encode()).decode()
    config = {"auths": {"cr.yandex": {"auth": credential}}}
    plugin_dir = original_config / "cli-plugins"
    if (plugin_dir / "docker-buildx").is_file():
        config["cliPluginsExtraDirs"] = [str(plugin_dir)]
    with (Path(folder) / "config.json").open("x") as handle:
        os.fchmod(handle.fileno(), 0o600)
        json.dump(config, handle)
    return env


def publish(tag):
    # Docker Desktop remembers source registries for layers in its local image
    # store. A previous Terraform destroy may have deleted that source registry.
    # A disposable BuildKit instance exports straight to the current registry.
    builder = "folio-" + secrets.token_hex(6)
    with tempfile.TemporaryDirectory() as folder:
        env = build_environment(folder)
        cmd = ["docker", "buildx"]
        subprocess.run(cmd + ["create", "--driver", "docker-container", "--name", builder],
                       env=env, check=True)
        try:
            print(f"Публикация через временный BuildKit: {tag}", flush=True)
            build = cmd + ["build", "--builder", builder, "--platform=linux/amd64",
                           "--provenance=false", "--output=type=registry,oci-mediatypes=false",
                           "--progress=plain", "--tag", tag, "."]
            for attempt in range(3):
                if attempt:
                    time.sleep(5)
                if subprocess.run(build, cwd=PROJECT, env=env).returncode == 0:
                    return
            sys.exit("Не удалось опубликовать образ. См. сообщение BuildKit выше.")
        finally:
            result = subprocess.run(cmd + ["rm", "--force", builder], env=env)
            if result.returncode:
                print(f"Не удалось убрать временный сборщик {builder}.", file=sys.stderr)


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
