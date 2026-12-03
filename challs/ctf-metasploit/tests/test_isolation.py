"""Propriétés transverses aux cinq services : lecture seule, aucun setuid, UID distincts."""


def test_root_filesystem_is_read_only(target):
    code, out = target.exec_root("touch /opt/test-write 2>&1; echo CODE=$?")
    assert "Read-only file system" in out.decode()
    assert b"CODE=1" in out


def test_no_setuid_or_setgid_binary(target):
    """Construction : voir le Dockerfile, qui échoue déjà s'il en reste un (outil PAM de MariaDB retiré).
    Reconfirmé ici contre le conteneur qui tourne, au cas où une image future en introduirait un."""
    code, out = target.exec_root(["find", "/", "-xdev", "-perm", "/6000", "-type", "f"])
    assert code == 0
    assert out == b""


def test_services_run_under_distinct_uids(target):
    code, out = target.exec_root(["ps", "-eo", "user,comm"])
    assert code == 0
    users = {line.split()[0] for line in out.decode().splitlines()[1:] if line.strip()}
    assert {"ftp", "irc", "www", "mysql", "ssh"} <= users
    assert "root" in users   # le superviseur, lui, reste root (ouverture des ports canoniques)
