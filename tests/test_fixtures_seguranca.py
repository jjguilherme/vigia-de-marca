"""Anti path traversal na resolução de fixtures: complementa test_fixtures.test_rota_invalida."""

import json

import pytest

from vigia.coleta.fonte import RotaDesconhecida
from vigia.coleta.fonte_fixtures import TransporteFixtures, caminho_fixture


@pytest.mark.parametrize(
    "caminho, params",
    [
        # ids fora do padrão
        ("/items/mlb5000000101", None),  # minúsculas
        ("/items/MLB", None),  # sem dígitos
        ("/items/MLBX1", None),
        ("/items/MLB1.json", None),
        ("/items/MLB1%2F..%2F..%2Fx", None),
        ("/items/MLB1\\..\\..\\x", None),
        ("/items/MLB1%00", None),
        ("/items/..%2F..%2Fusers%2F900001", None),
        ("/users/abc", None),
        ("/users/-1", None),
        ("/users/1 ", None),
        ("/users/1\n", None),
        ("/users/..%2F..%2Fx", None),
        ("/users/C:\\x", None),
        ("/products/MLB1%2F..%2Fx/items", None),
        ("/products/..\\x/items", None),
        # traversal com segmentos extras
        ("/items/MLB1/../../x", None),
        ("/users/900001/../../x", None),
        ("/products/MLB1/items/../../x", None),
        # EAN fora do padrão
        ("/products/search", {"product_identifier": "7899000000010\n"}),
        ("/products/search", {"product_identifier": "7899000000010/../x"}),
        ("/products/search", {"product_identifier": "1234567"}),  # 7 dígitos
        ("/products/search", {"product_identifier": "123456789012345"}),  # 15 dígitos
        # offset inválido não monta caminho
        ("/products/MLB1/items", {"offset": "-50"}),
        ("/products/MLB1/items", {"offset": "../x"}),
        # termo que não sobra nada depois do slug
        ("/products/search", {"q": "../.."}),
        ("/sites/MLB/search", {"q": "/\\%"}),
    ],
)
def test_segmentos_hostis_viram_rota_desconhecida(caminho, params):
    with pytest.raises(RotaDesconhecida):
        caminho_fixture(caminho, params)


@pytest.mark.parametrize(
    "caminho, termo",
    [
        ("/products/search", "../../etc/passwd"),
        ("/sites/MLB/search", "..\\..\\windows\\win.ini"),
        ("/sites/MLB/search", "%2e%2e%2f%2e%2e%2fx"),
    ],
)
def test_termo_de_busca_hostil_fica_dentro_da_pasta(caminho, termo):
    rel = caminho_fixture(caminho, {"q": termo})
    assert len(rel.parts) == 2
    assert ".." not in rel.parts
    assert all(c.isalnum() or c == "_" for c in rel.name)


def test_multiget_com_id_hostil_e_rejeitado_sem_ler_arquivo(tmp_path):
    # Arquivo-isca fora da pasta de fixtures; o MLB1 legítimo existe, então só o id hostil pode falhar.
    (tmp_path / "users").mkdir()
    (tmp_path / "users" / "900001.json").write_text(json.dumps({"id": 900001}), encoding="utf-8")
    (tmp_path / "ml" / "items").mkdir(parents=True)
    (tmp_path / "ml" / "items" / "MLB1.json").write_text(json.dumps({"id": "MLB1"}), encoding="utf-8")
    t = TransporteFixtures(tmp_path / "ml")
    assert t.get("/items", {"ids": "MLB1"}).corpo == [{"code": 200, "body": {"id": "MLB1"}}]
    for ids in ("../users/900001", "MLB1,..%2Fusers%2F900001", "MLB1,../../users/900001", "MLB1,MLB1\n"):
        with pytest.raises(RotaDesconhecida):
            t.get("/items", {"ids": ids})


def test_multiget_sem_ids_e_rota_desconhecida(tmp_path):
    with pytest.raises(RotaDesconhecida):
        TransporteFixtures(tmp_path).get("/items", {"ids": ",,"})
