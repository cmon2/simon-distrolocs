"""Unit tests for plaintext and SOPS-encrypted auth token reading."""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from simon_distrolocs.read_auth_token import (
    decrypt_sops_file,
    is_sops_encrypted_content,
    read_auth_token,
    resolve_sops_binary,
)
from simon_distrolocs.types import AuthType, GitSource


def _make_git_source(token_path: Path) -> GitSource:
    return GitSource(
        name="Test Source",
        list_repos_url="https://example.invalid/api/v1/repos",
        auth_type=AuthType.TOKEN,
        auth_token_path=token_path,
        cloning_destination=Path("/tmp/dest"),
    )


def _write_executable(path: Path, body: str) -> Path:
    path.write_text(body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


class TestSopsDetection(unittest.TestCase):
    """Verify SOPS content detection across formats without false positives."""

    def test_detects_json_binary_envelope(self) -> None:
        payload = json.dumps(
            {
                "data": "ENC[AES256_GCM,data:abc,iv:def,tag:ghi,type:str]",
                "sops": {"mac": "ENC[AES256_GCM,data:xyz]", "version": "3.9.4"},
            }
        )
        self.assertTrue(is_sops_encrypted_content(payload))

    def test_detects_dotenv_envelope(self) -> None:
        content = (
            "TOKEN=ENC[AES256_GCM,data:abc,type:str]\n"
            "sops_mac=ENC[AES256_GCM,data:xyz,type:str]\n"
            "sops_version=3.9.4\n"
        )
        self.assertTrue(is_sops_encrypted_content(content))

    def test_detects_yaml_envelope(self) -> None:
        content = (
            "token: ENC[AES256_GCM,data:abc,type:str]\n"
            "sops:\n"
            "    mac: ENC[AES256_GCM,data:xyz,type:str]\n"
            "    version: 3.9.4\n"
        )
        self.assertTrue(is_sops_encrypted_content(content))

    def test_detects_ini_envelope(self) -> None:
        content = (
            "[auth]\n"
            "token = ENC[AES256_GCM,data:abc,type:str]\n"
            "[sops]\n"
            "mac = ENC[AES256_GCM,data:xyz,type:str]\n"
            "version = 3.9.4\n"
        )
        self.assertTrue(is_sops_encrypted_content(content))

    def test_plaintext_tokens_are_not_detected_as_sops(self) -> None:
        samples = [
            "glpat-abc123XYZ\n",
            "ghp_0123456789abcdef\n",
            "tok_with_sops_word_inside\n",
            '{"token": "not-sops-json"}\n',
            "sops_version=1.0\n",  # missing sops_mac / sops_lastmodified
        ]
        for sample in samples:
            with self.subTest(sample=sample):
                self.assertFalse(is_sops_encrypted_content(sample))


class TestReadAuthToken(unittest.TestCase):
    """Verify GitSource.get_auth_token and read_auth_token behavior."""

    def test_reads_plaintext_token_and_strips_whitespace(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            token_file = Path(tmp_dir) / "token"
            token_file.write_text("  plain-token-value \n\n", encoding="utf-8")

            source = _make_git_source(token_file)
            self.assertEqual(source.get_auth_token(), "plain-token-value")

    def test_missing_file_and_empty_path_return_empty_string(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            missing = Path(tmp_dir) / "does-not-exist"
            self.assertEqual(_make_git_source(missing).get_auth_token(), "")
            self.assertEqual(_make_git_source(Path("")).get_auth_token(), "")
            self.assertEqual(_make_git_source(Path(tmp_dir)).get_auth_token(), "")

    def test_decrypts_sops_file_via_sops_bin_env_without_shell(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            args_log = tmp_path / "args.txt"
            fake_sops = _write_executable(
                tmp_path / "fake-sops",
                (
                    "#!/bin/sh\n"
                    f'printf "%s\\n" "$@" > "{args_log}"\n'
                    'printf "decrypted-secret-token\\n"\n'
                ),
            )
            token_file = tmp_path / "token with spaces"
            token_file.write_text(
                json.dumps(
                    {
                        "data": "ENC[AES256_GCM,data:abc,type:str]",
                        "sops": {"mac": "ENC[AES256_GCM,data:xyz]", "version": "3.9.4"},
                    }
                ),
                encoding="utf-8",
            )

            with mock.patch.dict(
                os.environ,
                {"SOPS_BIN": str(fake_sops), "LOCKODILE_SOPS_BIN": ""},
                clear=False,
            ):
                source = _make_git_source(token_file)
                self.assertEqual(source.get_auth_token(), "decrypted-secret-token")

            self.assertEqual(
                args_log.read_text(encoding="utf-8").splitlines(),
                ["--decrypt", str(token_file)],
            )

    def test_supports_lockodile_sops_bin_override(self) -> None:
        with mock.patch.dict(
            os.environ,
            {"SOPS_BIN": "", "LOCKODILE_SOPS_BIN": "/custom/sops"},
            clear=False,
        ):
            self.assertEqual(resolve_sops_binary(), "/custom/sops")

    def test_decryption_failure_returns_empty_string_never_ciphertext(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            failing_sops = _write_executable(
                tmp_path / "failing-sops",
                "#!/bin/sh\necho 'decryption failed' >&2\nexit 128\n",
            )
            token_file = tmp_path / "token"
            token_file.write_text(
                json.dumps(
                    {
                        "data": "ENC[AES256_GCM,data:ciphertext,type:str]",
                        "sops": {"mac": "ENC[AES256_GCM,data:xyz]", "version": "3.9.4"},
                    }
                ),
                encoding="utf-8",
            )

            with mock.patch.dict(
                os.environ,
                {"SOPS_BIN": str(failing_sops), "LOCKODILE_SOPS_BIN": ""},
                clear=False,
            ):
                result = _make_git_source(token_file).get_auth_token()

            self.assertEqual(result, "")
            self.assertNotIn("ENC[", result)

    def test_missing_sops_binary_returns_empty_string(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            token_file = Path(tmp_dir) / "token"
            token_file.write_text(
                json.dumps(
                    {
                        "data": "ENC[AES256_GCM,data:ciphertext,type:str]",
                        "sops": {"mac": "ENC[AES256_GCM,data:xyz]", "version": "3.9.4"},
                    }
                ),
                encoding="utf-8",
            )

            with mock.patch.dict(
                os.environ,
                {
                    "SOPS_BIN": str(Path(tmp_dir) / "nonexistent-sops-bin"),
                    "LOCKODILE_SOPS_BIN": "",
                },
                clear=False,
            ):
                self.assertEqual(decrypt_sops_file(token_file), "")
                self.assertEqual(read_auth_token(token_file), "")

    @unittest.skipUnless(
        shutil.which("sops") and shutil.which("age-keygen"),
        "requires sops and age-keygen on PATH",
    )
    def test_real_sops_age_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            key_file = tmp_path / "keys.txt"
            wrong_key_file = tmp_path / "wrong-keys.txt"
            subprocess.run(
                ["age-keygen", "-o", str(key_file)],
                capture_output=True,
                text=True,
                check=True,
            )
            subprocess.run(
                ["age-keygen", "-o", str(wrong_key_file)],
                capture_output=True,
                text=True,
                check=True,
            )
            pub_key = next(
                line.split(": ", 1)[1].strip()
                for line in key_file.read_text(encoding="utf-8").splitlines()
                if line.startswith("# public key: ")
            )

            token_file = tmp_path / "token"
            token_file.write_text("real-age-encrypted-token-987\n", encoding="utf-8")
            subprocess.run(
                [
                    "sops",
                    "--encrypt",
                    "--in-place",
                    "--age",
                    pub_key,
                    "--input-type",
                    "binary",
                    "--output-type",
                    "binary",
                    str(token_file),
                ],
                capture_output=True,
                text=True,
                check=True,
            )

            self.assertTrue(
                is_sops_encrypted_content(token_file.read_text(encoding="utf-8"))
            )

            with mock.patch.dict(
                os.environ,
                {
                    "SOPS_AGE_KEY_FILE": str(key_file),
                    "SOPS_BIN": "",
                    "LOCKODILE_SOPS_BIN": "",
                },
                clear=False,
            ):
                self.assertEqual(
                    _make_git_source(token_file).get_auth_token(),
                    "real-age-encrypted-token-987",
                )

            with mock.patch.dict(
                os.environ,
                {
                    "SOPS_AGE_KEY_FILE": str(wrong_key_file),
                    "SOPS_BIN": "",
                    "LOCKODILE_SOPS_BIN": "",
                },
                clear=False,
            ):
                self.assertEqual(_make_git_source(token_file).get_auth_token(), "")

    def test_verify_shell_scripts_reject_failed_sops_decryption(self) -> None:
        auth_dir = (
            Path(__file__).resolve().parents[1]
            / "src"
            / "simon_distrolocs"
            / "auth_verification"
        )
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            failing_sops = _write_executable(
                tmp_path / "failing-sops",
                "#!/bin/sh\nexit 1\n",
            )
            token_file = tmp_path / "token"
            token_file.write_text(
                json.dumps(
                    {
                        "data": "ENC[AES256_GCM,data:ciphertext,type:str]",
                        "sops": {"mac": "ENC[AES256_GCM,data:xyz]", "version": "3.9.4"},
                    }
                ),
                encoding="utf-8",
            )

            env = {
                **os.environ,
                "SOPS_BIN": str(failing_sops),
                "LOCKODILE_SOPS_BIN": "",
            }
            for script_name in ("verify_forgejo_token.sh", "verify_gitlab_token.sh"):
                with self.subTest(script=script_name):
                    proc = subprocess.run(
                        [
                            "bash",
                            str(auth_dir / script_name),
                            "https://127.0.0.1:1",
                            str(token_file),
                        ],
                        env=env,
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertNotEqual(proc.returncode, 0)
                    self.assertIn("Failed to decrypt SOPS token file", proc.stderr)


if __name__ == "__main__":
    unittest.main()
