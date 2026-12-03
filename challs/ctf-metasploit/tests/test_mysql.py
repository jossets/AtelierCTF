"""Port 3306 : MariaDB réel. Compte faible admin:password, lecture seule, sans privilège FILE.

Interrogé via le client ``mariadb`` déjà présent dans l'image (``mariadb --protocol=tcp``), exactement ce qu'un
module Metasploit ferait en parlant le protocole MySQL — pas de bibliothèque Python MySQL ajoutée pour autant.
"""
from conftest import FLAGS


def _sql(target, user: str, password: str, query: str):
    return target.exec_root(["mariadb", "--protocol=tcp", "-h", "127.0.0.1", "-u", user, f"-p{password}",
                             "-N", "-e", query])


def test_admin_password_logs_in(target):
    code, out = _sql(target, "admin", "password", "select 1")
    assert code == 0, out.decode(errors="replace")


def test_wrong_password_is_rejected(target):
    code, out = _sql(target, "admin", "not-the-password", "select 1")
    assert code != 0
    assert b"Access denied" in out


def test_secrets_table_holds_the_mysql_flag(target):
    code, out = _sql(target, "admin", "password", "select valeur from boutique.secrets where nom='flag'")
    assert code == 0, out.decode(errors="replace")
    assert out.decode().strip() == FLAGS["ctf-metasploit-mysql"]


def test_secrets_table_also_has_a_decoy_row(target):
    """Deux lignes dans boutique.secrets (voir build/mysql/init.sql) : un étudiant qui lit tout ne doit pas se
    tromper de ligne."""
    code, out = _sql(target, "admin", "password", "select nom from boutique.secrets order by nom")
    rows = out.decode().split()
    assert code == 0 and set(rows) == {"api_key_paiement", "flag"}


def test_admin_has_no_file_privilege(target):
    """Pas de LOAD_FILE/INTO OUTFILE : la table est la seule voie, pas de lecture de fichier arbitraire via SQL."""
    code, out = _sql(target, "admin", "password", "select load_file('/etc/passwd')")
    assert code != 0 or b"NULL" in out
    assert b"root:" not in out
