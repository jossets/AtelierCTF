"""Repli sans ``ATELIER_FLAGS`` (box mono-flag, non-régression de l'étape 5) : seule la capture vsftpd reçoit
``FLAG`` ; les autres reçoivent la valeur de remplacement plutôt que le flag du lanceur (le planter partout le
rendrait lisible par FTP anonyme, sans aucune exploitation).
"""
from conftest import NOT_CONFIGURED
from helpers import ftp_backdoor_shell, ftp_retr_via_prober, http_get, shell_run


def test_only_vsftpd_gets_the_single_flag(fresh_target):
    t = fresh_target({"FLAG": "ESNA_test_mono_flag_only"})

    anon = ftp_retr_via_prober(t, "flag.txt").decode().strip()
    assert anon == NOT_CONFIGURED   # pas "ESNA_test_mono_flag_only" : ce serait le flag vsftpd exposé en anonyme

    _, _, body = http_get(t.port(80), "/hidden/flag.txt")
    assert body.decode().strip() == NOT_CONFIGURED

    shell = ftp_backdoor_shell(t.port(21), t.port(6200))
    out = shell_run(shell, "cat ~/flag.txt")
    shell.close()
    assert "ESNA_test_mono_flag_only" in out
