"""Port 21 (+6200) : bannière, accès anonyme, porte dérobée vsftpd 2.3.4 (CVE-2011-2523)."""
from conftest import FLAGS
from helpers import Ftp, ftp_backdoor_shell, ftp_list_via_prober, ftp_retr_via_prober, shell_run


def test_banner_is_vsftpd_234(target):
    ftp = Ftp(target.port(21))
    assert ftp.banner.strip() == "220 (vsFTPd 2.3.4)"
    ftp.close()


def test_anonymous_login_and_listing(target):
    ftp = Ftp(target.port(21))
    assert ftp.cmd("USER anonymous").startswith("331")
    assert ftp.cmd("PASS anything@example.org").startswith("230")
    ftp.close()
    listing = ftp_list_via_prober(target)
    assert "flag.txt" in listing


def test_anonymous_retr_gives_the_ftp_anonymous_flag(target):
    data = ftp_retr_via_prober(target, "flag.txt")
    assert data.decode().strip() == FLAGS["ctf-metasploit-ftp-anonymous"]


def test_anonymous_cannot_escape_ftp_root(target):
    """RETR ne doit jamais atteindre un fichier hors de /srv/ftp (donc jamais un autre flag)."""
    for path in ("../../home/ftp/flag.txt", "/etc/passwd", "../../../../etc/shadow"):
        assert ftp_retr_via_prober(target, path) == b""


def test_login_rejected_without_anonymous_or_backdoor_trigger(target):
    ftp = Ftp(target.port(21))
    ftp.cmd("USER quelqu_un")
    assert ftp.cmd("PASS x").startswith("530")
    ftp.close()


def test_backdoor_opens_shell_with_ftp_uid_and_gives_the_vsftpd_flag(target):
    shell = ftp_backdoor_shell(target.port(21), target.port(6200))
    out = shell_run(shell, "id; cat ~/flag.txt")
    shell.close()
    assert "uid=2000(ftp) gid=2000(ftp)" in out
    assert FLAGS["ctf-metasploit-vsftpd-234"] in out


def test_backdoor_shell_cannot_read_other_services_flags(target):
    shell = ftp_backdoor_shell(target.port(21), target.port(6200))
    out = shell_run(shell, "cat /home/irc/flag.txt /var/www/html/hidden/flag.txt 2>&1")
    shell.close()
    assert "Permission denied" in out
    assert FLAGS["ctf-metasploit-unrealircd"] not in out
    assert FLAGS["ctf-metasploit-http-hidden"] not in out


def test_backdoor_shell_cannot_read_flags_from_proc_environ(target):
    """Le superviseur efface FLAG/ATELIER_FLAGS avant de lancer les services : /proc/*/environ ne doit jamais
    contenir un flag, quel que soit le pid (voir plant_flags dans build/supervisor.py)."""
    shell = ftp_backdoor_shell(target.port(21), target.port(6200))
    out = shell_run(shell, "cat /proc/[0-9]*/environ 2>/dev/null | tr '\\0' '\\n'")
    shell.close()
    assert "ESNA_test_" not in out
