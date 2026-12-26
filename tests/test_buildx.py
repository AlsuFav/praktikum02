"""Registry replacement must not reuse layer locations in the desktop image store."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

from tools import image


class DirectExport(unittest.TestCase):
    def exercise(self, results):
        tag = "cr.yandex/current-registry/vvot00-folio:ab01"
        with tempfile.TemporaryDirectory() as home:
            plugin = Path(home, "cli-plugins", "docker-buildx")
            plugin.parent.mkdir()
            plugin.touch()
            calls = []
            folders = []

            def docker(args, env, **kwargs):
                calls.append(args)
                folder = Path(env["DOCKER_CONFIG"])
                folders.append(folder)
                self.assertNotEqual(folder, Path(home))
                self.assertNotIn("YC_TOKEN", env)
                self.assertNotIn("BUILDX_CONFIG", env)
                self.assertNotIn("BUILDX_BUILDER", env)
                self.assertNotIn("DOCKER_CONTEXT", env)
                self.assertNotIn("test-token", " ".join(args))
                self.assertEqual(args[:2], ["docker", "buildx"])
                config = json.loads((folder / "config.json").read_text())
                self.assertEqual(config["cliPluginsExtraDirs"], [str(plugin.parent)])
                self.assertEqual(list(config["auths"]), ["cr.yandex"])
                if args[2] == "build":
                    self.assertIn("--output=type=registry,oci-mediatypes=false", args)
                    self.assertEqual(args[args.index("--tag")+1], tag)
                    self.assertIn("--platform=linux/amd64", args)
                    self.assertNotIn("--load", args)
                    self.assertEqual(args[args.index("--builder")+1], calls[0][-1])
                    return Mock(returncode=results.pop(0))
                return Mock(returncode=0)

            env = dict(YC_TOKEN="test-token", DOCKER_CONFIG=home, DOCKER_CONTEXT="desktop-linux",
                       DOCKER_HOST="unix:///test.sock", BUILDX_CONFIG=home, BUILDX_BUILDER="personal")
            with patch.dict(os.environ, env), patch.object(image.subprocess, "run", side_effect=docker), \
                    patch.object(image.time, "sleep"), patch("builtins.print"):
                success = 0 in results
                if success:
                    image.publish(tag)
                else:
                    with self.assertRaises(SystemExit):
                        image.publish(tag)
            self.assertFalse(results)
            self.assertEqual(calls[0][2:5], ["create", "--driver", "docker-container"])
            self.assertEqual(calls[-1][2:], ["rm", "--force", calls[0][-1]])
            self.assertFalse(any(f.exists() for f in folders))
            self.assertTrue(plugin.exists())

    def test_direct_publish(self):
        self.exercise([0])

    def test_retry_uses_the_same_temporary_builder(self):
        self.exercise([1, 0])

    def test_cleanup_when_publication_fails(self):
        self.exercise([1, 1, 1])
