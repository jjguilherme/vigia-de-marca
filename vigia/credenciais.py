from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values


@dataclass(frozen=True)
class Credenciais:
    client_id: str | None = None
    client_secret: str | None = field(default=None, repr=False)
    refresh_token: str | None = field(default=None, repr=False)
    access_token: str | None = field(default=None, repr=False)

    @property
    def completas(self) -> bool:
        return bool(self.access_token) or bool(self.client_id and self.client_secret and self.refresh_token)


def carregar_credenciais(arquivo_env: Path | None, ambiente: Mapping[str, str]) -> Credenciais:
    """Lê as credenciais do .env indicado e do ambiente (que tem prioridade), sem tocar em os.environ."""
    do_arquivo: dict[str, str | None] = {}
    if arquivo_env is not None and Path(arquivo_env).is_file():
        # interpolate=False: "${X}" no .env não deve puxar valores de os.environ por baixo dos panos.
        do_arquivo = dotenv_values(arquivo_env, interpolate=False)

    def valor(nome: str) -> str | None:
        for origem in (ambiente, do_arquivo):
            bruto = (origem.get(nome) or "").strip()
            if bruto:
                return bruto
        return None

    return Credenciais(
        client_id=valor("ML_CLIENT_ID"),
        client_secret=valor("ML_CLIENT_SECRET"),
        refresh_token=valor("ML_REFRESH_TOKEN"),
        access_token=valor("ML_ACCESS_TOKEN"),
    )
