"""Port 80 : en-tête serveur, page d'accueil, dossier leurre /backup/, dossier révélé /hidden/."""
from conftest import FLAGS
from helpers import http_get


def test_server_header_is_apache_2_4_54(target):
    status, headers, _ = http_get(target.port(80), "/")
    assert status == 200
    assert headers.get("Server") == "Apache/2.4.54"


def test_home_page_has_no_flag(target):
    _, _, body = http_get(target.port(80), "/")
    assert "ESNA_test_" not in body.decode()


def test_backup_is_a_decoy_without_the_flag(target):
    status, _, body = http_get(target.port(80), "/backup/")
    assert status == 200
    assert "ESNA_test_" not in body.decode()


def test_hidden_listing_reveals_the_flag_file(target):
    status, _, body = http_get(target.port(80), "/hidden/")
    assert status == 200
    assert "flag.txt" in body.decode()


def test_hidden_flag_file_matches_http_hidden_flag(target):
    status, _, body = http_get(target.port(80), "/hidden/flag.txt")
    assert status == 200
    assert body.decode().strip() == FLAGS["ctf-metasploit-http-hidden"]
