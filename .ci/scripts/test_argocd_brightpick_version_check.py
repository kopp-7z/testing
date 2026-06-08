"""Unit tests for argocd-brightpick-version-check.py.

Run with: python3 -m unittest .ci/scripts/test_argocd_brightpick_version_check.py

TODO: should run as part of CI workflow when changes are applied made to the tested script
not implemented yet as CI will get bigger overhaul at some point
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

SCRIPT_PATH = Path(__file__).resolve().parent / "argocd-brightpick-version-check.py"
_spec = importlib.util.spec_from_file_location("avc", SCRIPT_PATH)
avc = importlib.util.module_from_spec(_spec)
sys.modules["avc"] = avc  # required for @dataclass to resolve annotations
_spec.loader.exec_module(avc)


class TestClusterPathRegex(unittest.TestCase):
    def test_matches_cluster_path(self):
        m = avc.CLUSTER_PATH_RE.match("argocd/clusters/prod/robe01.brightpick.ai/values.yml")
        self.assertIsNotNone(m)
        self.assertEqual(m["env"], "prod")
        self.assertEqual(m["cluster"], "robe01")

    def test_matches_nested_path(self):
        m = avc.CLUSTER_PATH_RE.match(
            "argocd/clusters/staging/tfco02.brightpick.ai/overlays/x/y.yaml"
        )
        self.assertEqual((m["env"], m["cluster"]), ("staging", "tfco02"))

    def test_skips_env_overlay(self):
        self.assertIsNone(avc.CLUSTER_PATH_RE.match("argocd/clusters/prod/_env/foo.yml"))

    def test_skips_non_argocd(self):
        self.assertIsNone(avc.CLUSTER_PATH_RE.match("k8s/definitions/robe01.brightpick.ai/x.yml"))

    def test_skips_base(self):
        self.assertIsNone(avc.CLUSTER_PATH_RE.match("argocd/base/foo.yml"))


class TestAppVersionRegex(unittest.TestCase):
    def test_bare(self):
        m = avc.APP_VERSION_RE.search("APP_VERSION=1.2.3\n")
        self.assertEqual(m["v"], "1.2.3")

    def test_double_quoted(self):
        m = avc.APP_VERSION_RE.search('APP_VERSION="1.2.3"\n')
        self.assertEqual(m["v"], "1.2.3")

    def test_single_quoted(self):
        m = avc.APP_VERSION_RE.search("APP_VERSION='1.2.3'\n")
        self.assertEqual(m["v"], "1.2.3")

    def test_multiline_manifest(self):
        manifest = "FOO=bar\nAPP_VERSION=3.19.5\nBAZ=qux\n"
        m = avc.APP_VERSION_RE.search(manifest)
        self.assertEqual(m["v"], "3.19.5")

    def test_no_match(self):
        self.assertIsNone(avc.APP_VERSION_RE.search("OTHER_VERSION=1.0.0\n"))


class TestAffectedClusters(unittest.TestCase):
    def test_extracts_unique_clusters(self):
        files = [
            "argocd/clusters/prod/robe01.brightpick.ai/values.yml",
            "argocd/clusters/prod/robe01.brightpick.ai/overlay.yml",
            "argocd/clusters/staging/tfco02.brightpick.ai/values.yml",
            "k8s/definitions/foo.brightpick.ai/values.yml",
            "README.md",
        ]
        self.assertEqual(
            avc.affected_clusters(files),
            {("prod", "robe01"), ("staging", "tfco02")},
        )

    def test_empty_when_no_matches(self):
        self.assertEqual(avc.affected_clusters(["README.md", "argocd/base/foo.yml"]), set())


class TestChangedFiles(unittest.TestCase):
    def test_missing_env_exits(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(SystemExit):
                avc.changed_files()

    def test_invalid_json_exits(self):
        with mock.patch.dict(os.environ, {"CHANGED_FILES_JSON": "not json"}):
            with self.assertRaises(SystemExit):
                avc.changed_files()

    def test_non_array_exits(self):
        with mock.patch.dict(os.environ, {"CHANGED_FILES_JSON": '{"a": 1}'}):
            with self.assertRaises(SystemExit):
                avc.changed_files()

    def test_valid_array(self):
        with mock.patch.dict(os.environ, {"CHANGED_FILES_JSON": json.dumps(["a", "b"])}):
            self.assertEqual(avc.changed_files(), ["a", "b"])

    def test_coerces_to_str(self):
        with mock.patch.dict(os.environ, {"CHANGED_FILES_JSON": json.dumps([1, 2])}):
            self.assertEqual(avc.changed_files(), ["1", "2"])


class TestEffectiveIntuition(unittest.TestCase):
    def test_cluster_only(self):
        values = {
            "brightpick": {
                "intuition": {
                    "enabled": True,
                    "version": "3.19.5",
                    "helm_values": {
                        "fetch_configuration": {
                            "enabled": True,
                            "repository": "brightpick-configurations",
                            "branch": "robe01-v79",
                        }
                    },
                }
            }
        }
        result = avc.effective_intuition(values, {"name": "ns1"})
        self.assertTrue(result["enabled"])
        self.assertEqual(result["version"], "3.19.5")
        self.assertEqual(result["fetch_configuration"]["branch"], "robe01-v79")

    def test_namespace_overrides_version(self):
        values = {"brightpick": {"intuition": {"enabled": True, "version": "3.19.5"}}}
        ns = {"name": "ns1", "intuition": {"version": "3.20.0"}}
        result = avc.effective_intuition(values, ns)
        self.assertEqual(result["version"], "3.20.0")

    def test_namespace_can_disable(self):
        values = {"brightpick": {"intuition": {"enabled": True, "version": "3.19.5"}}}
        ns = {"name": "ns1", "intuition": {"enabled": False}}
        self.assertFalse(avc.effective_intuition(values, ns)["enabled"])

    def test_namespace_can_enable_when_cluster_disabled(self):
        values = {"brightpick": {"intuition": {"enabled": False}}}
        ns = {"name": "ns1", "intuition": {"enabled": True, "version": "3.19.5"}}
        result = avc.effective_intuition(values, ns)
        self.assertTrue(result["enabled"])

    def test_fetch_configuration_merge_namespace_wins(self):
        values = {
            "brightpick": {
                "intuition": {
                    "enabled": True,
                    "helm_values": {
                        "fetch_configuration": {
                            "enabled": True,
                            "repository": "brightpick-configurations",
                            "branch": "robe01-v79",
                        }
                    },
                }
            }
        }
        ns = {
            "name": "ns1",
            "intuition": {
                "helm_values": {"fetch_configuration": {"branch": "robe01-v80"}}
            },
        }
        result = avc.effective_intuition(values, ns)
        self.assertEqual(result["fetch_configuration"]["branch"], "robe01-v80")
        # non-overridden keys preserved from cluster
        self.assertEqual(
            result["fetch_configuration"]["repository"], "brightpick-configurations"
        )
        self.assertTrue(result["fetch_configuration"]["enabled"])

    def test_empty_values(self):
        result = avc.effective_intuition({}, {"name": "ns1"})
        self.assertFalse(result["enabled"])
        self.assertIsNone(result["version"])
        self.assertEqual(result["fetch_configuration"], {})

    def test_handles_explicit_none_blocks(self):
        # ytt may emit `intuition: null` or `helm_values: null`
        values = {"brightpick": {"intuition": None}}
        ns = {"name": "ns1", "intuition": None}
        result = avc.effective_intuition(values, ns)
        self.assertFalse(result["enabled"])


class TestIterTargets(unittest.TestCase):
    def _values_with_ns(self, ns_intuition: dict) -> dict:
        return {
            "brightpick": {
                "intuition": {"enabled": False},
                "namespaces": [{"name": "ns1", "intuition": ns_intuition}],
            }
        }

    def _capture(self, values):
        buf = io.StringIO()
        with redirect_stdout(buf):
            targets = list(avc.iter_targets(values, "prod", "robe01"))
        return targets, buf.getvalue()

    def test_happy_path(self):
        values = self._values_with_ns(
            {
                "enabled": True,
                "version": "3.19.5",
                "helm_values": {
                    "fetch_configuration": {
                        "enabled": True,
                        "repository": "https://github.com/brightpick/brightpick-configurations",
                        "branch": "robe01-v79",
                    }
                },
            }
        )
        targets, _ = self._capture(values)
        self.assertEqual(len(targets), 1)
        t = targets[0]
        self.assertEqual(t.env, "prod")
        self.assertEqual(t.cluster, "robe01")
        self.assertEqual(t.namespace, "ns1")
        self.assertEqual(t.intuition_version, "3.19.5")
        self.assertEqual(t.branch, "robe01-v79")

    def test_disabled_intuition_skipped(self):
        values = self._values_with_ns({"enabled": False, "version": "3.19.5"})
        targets, _ = self._capture(values)
        self.assertEqual(targets, [])

    def test_fetch_configuration_disabled_skipped(self):
        values = self._values_with_ns(
            {
                "enabled": True,
                "version": "3.19.5",
                "helm_values": {
                    "fetch_configuration": {
                        "enabled": False,
                        "repository": "brightpick-configurations",
                        "branch": "robe01-v79",
                    }
                },
            }
        )
        targets, _ = self._capture(values)
        self.assertEqual(targets, [])

    def test_other_repo_skipped_with_notice(self):
        values = self._values_with_ns(
            {
                "enabled": True,
                "version": "3.19.5",
                "helm_values": {
                    "fetch_configuration": {
                        "enabled": True,
                        "repository": "https://github.com/brightpick/brightpick-deployment",
                        "branch": "main",
                    }
                },
            }
        )
        targets, out = self._capture(values)
        self.assertEqual(targets, [])
        self.assertIn("::notice::", out)
        self.assertIn("brightpick-deployment", out)

    def test_missing_repository_skipped_with_notice(self):
        values = self._values_with_ns(
            {
                "enabled": True,
                "version": "3.19.5",
                "helm_values": {
                    "fetch_configuration": {"enabled": True, "branch": "x"}
                },
            }
        )
        targets, out = self._capture(values)
        self.assertEqual(targets, [])
        self.assertIn("::notice::", out)
        self.assertIn("<unset>", out)

    def test_missing_version_warns_and_skips(self):
        values = self._values_with_ns(
            {
                "enabled": True,
                "helm_values": {
                    "fetch_configuration": {
                        "enabled": True,
                        "repository": "brightpick-configurations",
                        "branch": "robe01-v79",
                    }
                },
            }
        )
        targets, out = self._capture(values)
        self.assertEqual(targets, [])
        self.assertIn("::warning::", out)

    def test_missing_branch_warns_and_skips(self):
        values = self._values_with_ns(
            {
                "enabled": True,
                "version": "3.19.5",
                "helm_values": {
                    "fetch_configuration": {
                        "enabled": True,
                        "repository": "brightpick-configurations",
                    }
                },
            }
        )
        targets, out = self._capture(values)
        self.assertEqual(targets, [])
        self.assertIn("::warning::", out)

    def test_no_namespaces(self):
        targets, _ = self._capture({"brightpick": {"namespaces": []}})
        self.assertEqual(targets, [])

    def test_cluster_wide_intuition_propagates(self):
        # version/repo defined cluster-wide, namespace only flips enabled
        values = {
            "brightpick": {
                "intuition": {
                    "enabled": False,
                    "version": "3.19.5",
                    "helm_values": {
                        "fetch_configuration": {
                            "enabled": True,
                            "repository": "brightpick-configurations",
                            "branch": "robe01-v79",
                        }
                    },
                },
                "namespaces": [{"name": "ns1", "intuition": {"enabled": True}}],
            }
        }
        targets, _ = self._capture(values)
        self.assertEqual(len(targets), 1)
        self.assertEqual(targets[0].intuition_version, "3.19.5")
        self.assertEqual(targets[0].branch, "robe01-v79")


class TestInitGitCredentials(unittest.TestCase):
    def test_missing_username_exits(self):
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "t"}, clear=True):
            with self.assertRaises(SystemExit):
                avc.init_git_credentials()

    def test_missing_token_exits(self):
        with mock.patch.dict(os.environ, {"GITHUB_USERNAME": "u"}, clear=True):
            with self.assertRaises(SystemExit):
                avc.init_git_credentials()


class TestConfigurationsRepoFiltering(unittest.TestCase):
    def test_cluster_tags_filters_by_substring(self):
        repo = avc.ConfigurationsRepo()
        repo._tags = ["robe01-v78", "robe01-v79", "tfco02-v4", "tfco02-v40", "other-v1"]
        self.assertEqual(repo.cluster_tags("robe01"), ["robe01-v78", "robe01-v79"])
        self.assertEqual(repo.cluster_tags("tfco02"), ["tfco02-v4", "tfco02-v40"])
        self.assertEqual(repo.cluster_tags("missing"), [])


if __name__ == "__main__":
    unittest.main()
