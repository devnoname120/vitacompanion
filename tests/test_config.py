"""Runs src/config.c against files in a folder."""
import os
import pathlib
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]

FCNTL = """#pragma once
typedef int SceUID;
#define SCE_O_RDONLY 1
#define SCE_O_WRONLY 2
#define SCE_O_CREAT 4
#define SCE_O_TRUNC 8
SceUID sceIoOpen(const char *path, int flags, int mode);
int sceIoRead(SceUID fd, void *data, unsigned int size);
int sceIoWrite(SceUID fd, const void *data, unsigned int size);
int sceIoClose(SceUID fd);
int sceIoRemove(const char *path);
int sceIoRename(const char *from, const char *to);
"""

STAT = "int sceIoMkdir(const char *path, int mode);\n"

# The program runs "get key" or "set key value", like the Vita would.
HARNESS = r"""
#include "config.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <psp2/io/fcntl.h>
#include <psp2/io/stat.h>
#include <psp2/kernel/threadmgr.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

int sceKernelDelayThread(unsigned int delay) { return usleep(delay); }

/* "race": two threads that each keep changing their own setting. */
static void *change(void *key)
{
    char value[8];
    int i;

    for (i = 0; i <= 200; ++i)
    {
        snprintf(value, sizeof(value), "%d", i);
        if (config_set(key, value) < 0)
            exit(3);
    }
    return NULL;
}

static int result_of(int result)
{
    return result < 0 ? (int)(0x80010000 | errno) : result;
}
static const char *host(const char *path)
{
    static const char prefix[] = "ur0:tai/";

    assert(!strncmp(path, prefix, strlen(prefix)));
    return path + strlen(prefix);
}
static int fails(const char *what)
{
    const char *failure = getenv("FAIL");

    return failure && !strcmp(failure, what);
}
SceUID sceIoOpen(const char *path, int flags, int mode)
{
    if (flags == SCE_O_RDONLY)
        return fails("read") ? (int)0x80010005 :
            result_of(open(host(path), O_RDONLY));
    assert(flags == (SCE_O_WRONLY | SCE_O_CREAT | SCE_O_TRUNC));
    return result_of(open(host(path), O_WRONLY | O_CREAT | O_TRUNC, mode));
}
int sceIoRead(SceUID fd, void *data, unsigned int size)
{
    return result_of(read(fd, data, size));
}
int sceIoWrite(SceUID fd, const void *data, unsigned int size)
{
    return fails("write") ? (int)0x8001001C : result_of(write(fd, data, size));
}
int sceIoClose(SceUID fd) { return result_of(close(fd)); }
int sceIoRemove(const char *path) { return result_of(unlink(host(path))); }
int sceIoMkdir(const char *path, int mode)
{
    return result_of(mkdir(host(path), mode));
}
int sceIoRename(const char *from, const char *to)
{
    if (fails("power"))
        exit(9);
    if (access(host(to), F_OK) == 0)
        return (int)0x80010011; /* unlike on a PC */
    return result_of(rename(host(from), host(to)));
}

int main(int argc, char **argv)
{
    char value[16];

    if (argc == 3 && !strcmp(argv[1], "start"))
        return config_start(!strcmp(argv[2], "auto")) < 0;
    if (argc == 4 && !strcmp(argv[1], "remember"))
        return state_set(argv[2], argv[3]) < 0;
    if (argc == 3 && !strcmp(argv[1], "recall"))
    {
        if (state_get(argv[2], value, sizeof(value)) < 0)
            return 1;
        fputs(value, stdout);
        return 0;
    }
    if (argc == 2)
    {
        pthread_t other;

        assert(!pthread_create(&other, NULL, change, "one"));
        change("two");
        return pthread_join(other, NULL);
    }
    if (argc == 4)
        return config_set(argv[2], argv[3]) < 0;
    if (config_get(argv[2], value, sizeof(value)) < 0)
        return 1;
    fputs(value, stdout);
    return 0;
}
"""


class ConfigTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.build.cleanup)
        tmp = pathlib.Path(cls.build.name)
        (tmp / "psp2" / "io").mkdir(parents=True)
        (tmp / "psp2" / "io" / "fcntl.h").write_text(FCNTL, encoding="utf-8")
        (tmp / "psp2" / "io" / "stat.h").write_text(STAT, encoding="utf-8")
        (tmp / "psp2" / "kernel").mkdir()
        (tmp / "psp2" / "kernel" / "threadmgr.h").write_text(
            "int sceKernelDelayThread(unsigned int delay);\n",
            encoding="utf-8")
        (tmp / "test.c").write_text(HARNESS, encoding="utf-8")
        cls.program = tmp / "config"
        subprocess.run([os.environ.get("CC", "cc"), "-std=gnu99", "-Wall",
                        "-Wextra", "-g", "-fsanitize=address", "-I", str(tmp),
                        "-I", str(ROOT / "src"), str(tmp / "test.c"),
                        str(ROOT / "src" / "config.c"), "-o",
                        str(cls.program)], check=True)

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tai = pathlib.Path(directory.name)
        self.folder = self.tai / "vitacompanion"
        self.folder.mkdir()
        self.file = self.folder / "vitacompanion.cfg"
        self.new = self.folder / "vitacompanion.cfg.new"

    def run_program(self, *arguments, fail=""):
        result = subprocess.run(
            [str(self.program), *arguments], cwd=self.tai,
            env={**os.environ, "FAIL": fail}, capture_output=True, text=True,
            timeout=30)
        self.assertEqual("", result.stderr)
        return result

    def get(self, key, **options):
        result = self.run_program("get", key, **options)
        return result.stdout if result.returncode == 0 else None

    def set(self, key, value, **options):
        return self.run_program("set", key, value, **options).returncode

    def test_changes_at_the_same_time_are_all_kept(self):
        self.assertEqual(0, self.run_program("race").returncode)
        self.assertEqual("200", self.get("one"))
        self.assertEqual("200", self.get("two"))

    def test_created_with_comments_and_defaults(self):
        self.assertEqual(0, self.run_program("start", "manual").returncode)
        text = self.file.read_text()
        for key, value in {"nosleep": "always", "power_button_on_battery": "standby",
                           "power_button_on_charge": "screen_off",
                           "restart_on_crash": "off", "usb": "manual",
                           "wifi": "reconnect"}.items():
            self.assertEqual(value, self.get(key))
            # A comment with every value right before each setting.
            comment = text.split(f"\n{key}=")[0].rsplit("\n", 1)[1]
            self.assertTrue(comment.startswith("# "), key)
            self.assertIn(value, comment)
        self.assertEqual([self.file], list(self.folder.iterdir()))
        self.assertLess(max(map(len, text.splitlines())), 100)

        # Nothing to add: the file is left alone.
        before = self.file.stat().st_mtime_ns, self.file.stat().st_ino
        self.assertEqual(0, self.run_program("start", "auto").returncode)
        self.assertEqual(
            before, (self.file.stat().st_mtime_ns, self.file.stat().st_ino))
        self.assertEqual("manual", self.get("usb"))

    def test_files_of_version_1_14_are_moved(self):
        self.folder.rmdir()
        self.assertEqual(0, self.run_program("start", "manual").returncode)
        self.assertEqual("always", self.get("nosleep"))
        text = self.file.read_bytes().replace(b"always\n", b"never\n")
        self.file.unlink()
        old = self.tai / "vitacompanion.cfg"
        old_state = self.tai / "vitacompanion_state.cfg"

        # The folder may be there already, with the plugins.
        for name in ("vitacompanion.cfg", "vitacompanion.cfg.new"):
            (self.tai / name).write_bytes(text)
            old_state.write_bytes(b"syscon_backup=1\n")
            self.assertEqual(0, self.run_program("start", "manual").returncode)
            self.assertEqual("never", self.get("nosleep"))
            self.assertEqual(
                "1", self.run_program("recall", "syscon_backup").stdout)
            self.assertEqual([self.folder], list(self.tai.iterdir()))
            for file in self.folder.iterdir():
                file.unlink()

        # Newer files are not replaced.
        self.file.write_bytes(text)
        old.write_bytes(b"nosleep=plugged\n")
        self.assertEqual(0, self.run_program("start", "manual").returncode)
        self.assertEqual("never", self.get("nosleep"))
        self.assertEqual(b"nosleep=plugged\n", old.read_bytes())

    def test_missing_settings_are_added(self):
        self.file.write_bytes(b"# mine\r\nnosleep=never\r\nother=1")
        self.assertEqual(0, self.run_program("start", "auto").returncode)
        content = self.file.read_bytes()
        self.assertTrue(
            content.startswith(b"# mine\r\nnosleep=never\r\nother=1\n\n# "))
        self.assertEqual(1, content.count(b"nosleep="))
        self.assertEqual("never", self.get("nosleep"))
        self.assertEqual("auto", self.get("usb"))
        self.assertEqual("off", self.get("restart_on_crash"))

    def test_state_has_its_own_file(self):
        state = self.folder / "vitacompanion_state.cfg"
        self.assertEqual(
            0, self.run_program("remember", "starts", "2").returncode)
        self.assertEqual(
            0, self.run_program("remember", "starts", "3").returncode)
        self.assertEqual([state], list(self.folder.iterdir()))
        self.assertEqual(
            b"# Written by VitaCompanion. Do not change it.\nstarts=3\n",
            state.read_bytes())
        self.assertEqual("3", self.run_program("recall", "starts").stdout)
        self.assertIsNone(self.get("starts"))

    def test_get(self):
        self.assertIsNone(self.get("usb"))
        self.file.write_bytes(
            b"# usb=comment\r\n\r\nusbx=1\nno value\n  usb = auto \r\n"
            b"usb=second\nempty=\nlong=0123456789abcdef\nlast=x=y")
        self.assertEqual("auto", self.get("usb"))
        self.assertEqual("", self.get("empty"))
        self.assertEqual("x=y", self.get("last"))
        for key in ("us", "no value", "long", "# usb", ""):
            self.assertIsNone(self.get(key), key)

    def test_set_keeps_the_rest(self):
        self.assertEqual(0, self.set("other", "1"))
        self.assertEqual(0, self.set("more", "2"))
        self.assertEqual(0, self.set("other", "long"))
        self.assertTrue(self.file.read_bytes().startswith(b"# Settings of"))
        self.assertTrue(
            self.file.read_bytes().endswith(b".\nother=long\nmore=2\n"))

        self.file.write_bytes(b"# mine\r\n nosleep = on \r\n\r\nother=1")
        self.assertEqual(0, self.set("nosleep", "battery"))
        self.assertEqual(0, self.set("x", "manual"))
        self.assertEqual(
            b"# mine\r\nnosleep=battery\r\n\r\nother=1\nx=manual\n",
            self.file.read_bytes())
        self.assertEqual([self.file], list(self.folder.iterdir()))

    def test_edited_on_windows(self):
        self.file.write_bytes(
            b"\xef\xbb\xbfnosleep=plugged\r\n# mine\r\nusb=auto\r\n")
        self.assertEqual("plugged", self.get("nosleep"))
        self.assertEqual("auto", self.get("usb"))
        self.assertEqual(0, self.set("nosleep", "never"))
        self.assertEqual(0, self.set("usb", "manual"))
        self.assertEqual(
            b"\xef\xbb\xbfnosleep=never\r\n# mine\r\nusb=manual\r\n",
            self.file.read_bytes())
        self.file.write_bytes(b"\xef\xbb\xbf")
        self.assertEqual(0, self.set("usb", "auto"))
        self.assertEqual("auto", self.get("usb"))

    def test_failures_keep_the_file(self):
        self.file.write_bytes(b"usb=auto\n")
        for failure in ("read", "write"):
            self.assertNotEqual(0, self.set("usb", "manual", fail=failure))
            self.assertEqual([self.file], list(self.folder.iterdir()))
            self.assertEqual(b"usb=auto\n", self.file.read_bytes())
        self.assertNotEqual(0, self.set("usb", "x" * 200))
        self.file.write_bytes(b"#" * 4097)
        self.assertNotEqual(0, self.set("usb", "manual"))
        self.assertEqual(4097, self.file.stat().st_size)
        # It would be too long to be read again.
        self.file.write_bytes(b"#" * 4090 + b"\n")
        self.assertNotEqual(0, self.set("usb", "manual"))
        self.assertEqual(4091, self.file.stat().st_size)
        self.assertNotEqual(0, self.run_program("start", "manual").returncode)
        self.assertEqual(4091, self.file.stat().st_size)
        self.file.write_bytes(b"nosleep=never\n")
        self.assertNotEqual(
            0, self.run_program("start", "auto", fail="read").returncode)
        self.assertEqual(b"nosleep=never\n", self.file.read_bytes())

    def test_power_loss_while_replacing(self):
        self.file.write_bytes(b"nosleep=never\nusb=auto\n")
        self.assertEqual(9, self.set("usb", "manual", fail="power"))
        self.assertEqual([self.new], list(self.folder.iterdir()))
        self.assertEqual("manual", self.get("usb"))
        self.assertEqual(0, self.set("usb", "auto"))
        self.assertEqual([self.file], list(self.folder.iterdir()))
        self.assertEqual(b"nosleep=never\nusb=auto\n", self.file.read_bytes())


if __name__ == "__main__":
    unittest.main()
