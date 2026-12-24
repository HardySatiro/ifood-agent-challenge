#!/usr/bin/env python3
"""Ferramenta determinística da consultoria Dona Maria.

Lê as duas abas do Excel (Despensa e Precos), deriva o custo unitário de cada
ingrediente e calcula:
  - o que já está na despensa e em que quantidade;
  - o que falta comprar e quanto custa;
  - o CMV do prato (quantidade usada x custo unitário);
  - preço mínimo e cenários de preço com a taxa de 10% da plataforma.

Uso:
  .venv/bin/python tools/despensa.py inventory
  .venv/bin/python tools/despensa.py lookup frango
  .venv/bin/python tools/despensa.py buy queijo mussarela 0.5 kg
  .venv/bin/python tools/despensa.py match recipes/frango-grelhado-batatas-arroz.json
  .venv/bin/python tools/despensa.py price recipes/frango-grelhado-batatas-arroz.json
  .venv/bin/python tools/despensa.py quote recipes/frango-grelhado-batatas-arroz.json --scenario margem-20

Movimentação de estoque (a ferramenta é a única escrita; usa o perfil padrão da Dona Maria):
  .venv/bin/python tools/despensa.py stock consume arroz 2.5 kg --motivo "lasanha"
  .venv/bin/python tools/despensa.py stock restock arroz 1 kg --preco 6.00
  .venv/bin/python tools/despensa.py stock adjust arroz 4 kg --motivo "conta física"
  .venv/bin/python tools/despensa.py stock history --item arroz

Perfil/orçamento da Dona Maria (também somente pela ferramenta):
  .venv/bin/python tools/despensa.py cliente equipment --item forno --value false
  .venv/bin/python tools/despensa.py cliente budget --value 20

Todas as saídas são em R$ e em unidades de base (kg, L, un). Nunca edite
data/despensa_revisada.json, data/estoque_movimentos.json ou o config do perfil direto: o arquivo de movimentos é o ledger e
o config é o perfil do cliente. Os comandos acima validam, gravam de forma
atômica e registram o histórico."""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import difflib
import json
import math
import os
import re
import sys
import uuid
from pathlib import Path
from typing import Any

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None  # type: ignore[assignment]

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_JSON = ROOT / "data" / "despensa_revisada.json"
DEFAULT_CONFIG = ROOT / "config.json"
DEFAULT_XLSX = ROOT / "despensa_dona_maria.xlsx"  # legado: planilha com duas abas
DEFAULT_ESTIMATES = ROOT / "data" / "precos_estimados.json"
DEFAULT_MOVEMENTS = ROOT / "data" / "estoque_movimentos.json"
DEFAULT_NUMERO = "554195116212"
DEFAULT_BUDGET = 80.00
DEFAULT_FEE = 0.10


# ---------------------------------------------------------------------------
# Normalização e unidades
# ---------------------------------------------------------------------------

def norm(value: str) -> str:
    """Normaliza nome para comparação: minúsculas, sem acento, espaços únicos."""
    import unicodedata

    value = unicodedata.normalize("NFKD", str(value)).encode("ascii", "ignore").decode()
    return " ".join(value.strip().lower().split())


def _package_qty(qty: float, unit: str) -> tuple[float, str, str]:
    """Converte quantidade/unidade da planilha para base (kg, L ou un).

    Retorna (quantidade_base, unidade_base, observacao_do_embalagem).
    """
    u = (unit or "").strip().lower()
    q = float(qty)

    # Embalagens descritas na própria unidade.
    if "balde" in u and "kg" in u:
        size = float("".join(ch for ch in u.split("balde", 1)[1] if ch.isdigit() or ch == "."))
        return q * size, "kg", u
    if u.startswith("un") and "g" in u and "ml" not in u:
        size = float("".join(ch for ch in u.split("un", 1)[1] if ch.isdigit() or ch == "."))
        return q * size / 1000.0, "kg", u
    if u.startswith("un") and "ml" in u:
        size = float("".join(ch for ch in u.split("un", 1)[1] if ch.isdigit() or ch == "."))
        return q * size / 1000.0, "L", u

    if u in {"kg", "quilo", "kilograma", "kilogramas"}:
        return q, "kg", u
    if u in {"g", "gr", "grama", "gramas"}:
        return q / 1000.0, "kg", u
    if u in {"l", "litro", "litro(s)", "litros"}:
        return q, "L", u
    if u in {"ml", "mililitro", "mililitros"}:
        return q / 1000.0, "L", u
    if u in {"un", "unidade", "unidades", "pct", "pacote"}:
        return q, "un", u
    return q, u, u


def recipe_qty(qty: float, unit: str) -> tuple[float, str]:
    """Converte a quantidade de uma receita para base (kg, L ou un)."""
    u = (unit or "").strip().lower()
    q = float(qty)
    if u in {"kg", "quilo", "kilograma", "kilogramas"}:
        return q, "kg"
    if u in {"g", "gr", "grama", "gramas"}:
        return q / 1000.0, "kg"
    if u in {"l", "litro", "litros"}:
        return q, "L"
    if u in {"ml", "mililitro", "mililitros"}:
        return q / 1000.0, "L"
    if u in {"un", "unidade", "unidades", "pct", "pacote"}:
        return q, "un"
    # Receitas podem escrever "xícara" etc.; aqui não são usadas.
    return q, u


def fmt_qty(q: float, unit: str) -> str:
    if unit == "kg":
        return f"{q:.3f} kg".replace(".000 kg", " kg")
    if unit == "L":
        return f"{q:.3f} L".replace(".000 L", " L")
    return f"{q:.0f} {unit}"


def br(value: float, decimals: int = 2) -> str:
    """Formata número no padrão brasileiro (R$ 1.234,56)."""
    s = f"{value:,.{decimals}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def r2(value: float) -> float:
    return round(value + 1e-9, 2)


def ceil_cents(value: float) -> float:
    """Arredonda para cima no centavo, evitando preço abaixo do mínimo."""
    return math.ceil(value * 100 - 1e-9) / 100.0


# ---------------------------------------------------------------------------
# Leitura da despensa
# ---------------------------------------------------------------------------

def load_estimates(path: Path = DEFAULT_ESTIMATES) -> dict[str, dict[str, float]]:
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    out: dict[str, dict[str, float]] = {}
    for name, item in data.items():
        qty = float(item["quantidade"])
        price = float(item["preco_total"])
        out[norm(name)] = {
            "preco_total": price,
            "quantidade": qty,
            "unidade": item.get("unidade", "kg"),
            "custo_unitario": price / qty if qty else 0.0,
        }
    return out


ALIASES = {
    "peito de frango": "peito de frango",
    "carne moida": "carne moida (patinho)",
    "carne moida patinho": "carne moida (patinho)",
    "carne de panela": "carne de panela (acem)",
    "polenta": "polenta (fuba)",
    "salsinha": "salsinha (cheiro-verde)",
    "caldo de carne": "caldo de carne (tempero)",
    "acafrao": "acafrao em po (curcuma)",
    "azeite": "azeite de oliva extra virgem",
    "leite": "leite integral",
}


def load_config(path: Path = DEFAULT_CONFIG) -> tuple[float, float]:
    """Lê orçamento e taxa da plataforma do config.json.

    Aceita os campos no topo ou em `negocio/`.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SystemExit(
            f"config.json não encontrado: {path}. "
            "Crie com 'orcamento_complementos' e 'taxa_plataforma' "
            "ou com 'negocio.orcamento_complementos' e 'negocio.taxa_plataforma'."
        )
    negocio = data.get("negocio") if isinstance(data.get("negocio"), dict) else {}
    budget = float(data.get("orcamento_complementos", negocio.get("orcamento_complementos", DEFAULT_BUDGET)))
    platform_fee = float(data.get("taxa_plataforma", negocio.get("taxa_plataforma", DEFAULT_FEE)))
    if budget < 0:
        raise SystemExit(f"Orçamento inválido em {path}: R$ {budget:.2f}")
    if not 0 <= platform_fee < 0.90:
        raise SystemExit(f"Taxa da plataforma inválida em {path}: {platform_fee:.2%}")
    return budget, platform_fee


def parse_money(value: str | float) -> float:
    """Aceita 80, 80.00, R$ 80,00 ou 1.234,56."""
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace("R$", "").replace(" ", "")
    if not text:
        raise ValueError("valor monetário vazio")
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    return float(text)


def load_pantry_json(path: Path = DEFAULT_JSON) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, str]]:
    """Lê o JSON da despensa revisada (uma linha por ingrediente)."""
    if not path.exists():
        raise SystemExit(
            f"JSON da despensa não encontrado: {path}. "
            "Gere com: .venv/bin/python tools/convert_despensa.py"
        )

    data = json.loads(path.read_text(encoding="utf-8"))
    items = data.get("ingredientes")
    if not isinstance(items, list) or not items:
        raise SystemExit(f"JSON da despensa sem a lista 'ingredientes': {path}")

    stock: dict[str, dict[str, Any]] = {}
    price_by_name: dict[str, dict[str, Any]] = {}

    for raw in items:
        if "ingrediente" not in raw:
            raise SystemExit(f"Linha sem 'ingrediente' no JSON: {raw!r}")
        name = str(raw["ingrediente"]).strip()
        key = norm(name)
        if key in stock:
            raise SystemExit(f"Ingrediente duplicado no JSON: '{name}'.")

        if "quantidade_em_estoque" not in raw or "quantidade_comprada" not in raw:
            raise SystemExit(f"Quantidade ausente para '{name}' no JSON.")

        qty = float(raw["quantidade_em_estoque"])
        unit = str(raw.get("unidade_estoque") or "").strip()
        base_qty, base_unit, note = _package_qty(qty, unit)
        if base_qty <= 0:
            raise SystemExit(f"Quantidade em estoque inválida para '{name}'.")

        pqty = float(raw["quantidade_comprada"])
        punit = str(raw.get("unidade_comprada") or "").strip()
        pbase_qty, pbase_unit, pnote = _package_qty(pqty, punit)
        if pbase_unit != base_unit:
            raise SystemExit(
                f"Unidade base diferente para '{name}': estoque em {base_unit}, "
                f"preço em {pbase_unit}."
            )
        if pbase_qty <= 0:
            raise SystemExit(f"Quantidade comprada inválida para '{name}'.")

        price = raw.get("preco_total_pago")
        if price is None:
            raise SystemExit(f"Preço ausente para '{name}' no JSON.")
        price = float(price)
        unit_cost = r2(price / pbase_qty)

        price_by_name[key] = {
            "nome": name,
            "quantidade_comprada": pqty,
            "unidade_comprada": punit,
            "preco_total": price,
            "base_qty": pbase_qty,
            "base_unit": pbase_unit,
            "custo_unitario": unit_cost,
            "embalagem": pnote or punit,
        }
        stock[key] = {
            "nome": name,
            "quantidade": qty,
            "unidade": unit,
            "quantidade_comprada": pqty,
            "unidade_comprada": punit,
            "base_qty": base_qty,
            "base_unit": base_unit,
            "custo_unitario": unit_cost,
            "preco_total": price,
            "embalagem": note or pnote or punit,
        }

    return stock, price_by_name, ALIASES


# ---------------------------------------------------------------------------
# Estoque mutável: um único dono dos dados (o arquivo de movimentos)
# ---------------------------------------------------------------------------

def now_iso() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def empty_state() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "atualizado_em": now_iso(),
        "itens_extra": [],
        "movimentos": [],
    }


def load_state(path: Path) -> dict[str, Any]:
    if not path.exists():
        return empty_state()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SystemExit(f"JSON de movimentos inválido em {path}: {exc}")
    if not isinstance(data, dict):
        raise SystemExit(f"JSON de movimentos deve ser um objeto: {path}")
    if data.get("schema_version", 1) != 1:
        raise SystemExit(f"Versão de schema não suportada em {path}: {data.get('schema_version')}")
    data.setdefault("itens_extra", [])
    data.setdefault("movimentos", [])
    if not isinstance(data["itens_extra"], list) or not isinstance(data["movimentos"], list):
        raise SystemExit(f"Estrutura inválida em {path}: itens_extra/movimentos devem ser listas.")
    return data


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


@contextlib.contextmanager
def _locked(path: Path):
    """Lock por arquivo para leitura-modificação-escrita concorrente."""
    lock = path.with_name(path.name + ".lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    if fcntl is None:
        yield
        return
    with open(lock, "a+") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def save_state(path: Path, state: dict[str, Any]) -> None:
    state["atualizado_em"] = now_iso()
    with _locked(path):
        _atomic_write_json(path, state)


def append_history(config: dict[str, Any], resumo: str, campos: list[str]) -> None:
    history = config.setdefault("historico", [])
    history.append(
        {
            "data": dt.date.today().isoformat(),
            "resumo": resumo,
            "campos": campos,
        }
    )


def _extra_item(extra: dict[str, Any]) -> dict[str, Any]:
    qty = float(extra.get("quantidade_base") or 0)
    unit = str(extra.get("unidade_base") or "kg")
    price = float(extra.get("preco_total") or extra.get("preco_total_pago") or 0)
    unit_cost = r2(price / qty) if qty > 0 else 0.0
    return {
        "nome": str(extra["ingrediente"]),
        "quantidade": qty,
        "unidade": unit,
        "quantidade_comprada": qty,
        "unidade_comprada": str(extra.get("unidade_comprada") or unit),
        "base_qty": qty,
        "base_unit": unit,
        "custo_unitario": unit_cost,
        "preco_total": price,
        "embalagem": str(extra.get("embalagem") or unit),
        "_custo_total": qty * unit_cost,
    }


def _base_purchase_qty(item: dict[str, Any], fallback: float) -> float:
    qty = item.get("quantidade_comprada")
    if qty is None:
        return fallback
    try:
        base_qty, base_unit, _ = _package_qty(
            qty, str(item.get("unidade_comprada") or "")
        )
    except (TypeError, ValueError):
        return fallback
    if base_unit != item["base_unit"]:
        return fallback
    return float(base_qty)


def build_effective_stock(
    base_stock: dict[str, dict[str, Any]],
    state: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    """Aplica movimentos sobre a base e devolve estoque/custo efetivo.

    A base (JSON das planilhas) é o lote original. `itens_extra` guarda lotes
    novos criados por `restock`. Movimentos são deltas em unidade base.
    """
    items: dict[str, dict[str, Any]] = {}
    for key, item in base_stock.items():
        qty = float(item["base_qty"])
        unit_cost = float(item.get("custo_unitario") or 0)
        copy = dict(item)
        copy["base_qty"] = qty
        copy["_custo_total"] = qty * unit_cost
        copy["_compras_qty"] = _base_purchase_qty(item, qty)
        copy["_compras_preco"] = float(item.get("preco_total") or 0)
        items[key] = copy

    for extra in state.get("itens_extra", []):
        key = norm(extra["ingrediente"])
        if key in items:
            raise SystemExit(
                f"Item '{extra['ingrediente']}' existe na despensa base; "
                "use `stock restock` em vez de criar um item extra."
            )
        extra_item = _extra_item(extra)
        extra_item["_compras_qty"] = float(extra_item["quantidade_comprada"] or 0)
        extra_item["_compras_preco"] = float(
            extra.get("preco_total") or extra.get("preco_total_pago") or 0
        )
        items[key] = extra_item

    for movimento in state.get("movimentos", []):
        key = norm(str(movimento.get("ingrediente", "")))
        if key not in items:
            raise SystemExit(
                f"Movimento '{movimento.get('id')}' refere a ingrediente desconhecido: "
                f"'{movimento.get('ingrediente')}'."
            )
        item = items[key]
        tipo = str(movimento.get("tipo", ""))
        if tipo == "consumo":
            qty = abs(float(movimento.get("delta") or 0))
            if qty > float(item["base_qty"]) + 1e-9:
                raise SystemExit(
                    f"Estoque insuficiente para '{item['nome']}': "
                    f"tentou usar {fmt_qty(qty, item['base_unit'])}, "
                    f"disponível {fmt_qty(item['base_qty'], item['base_unit'])}."
                )
            unit_cost = (
                float(item["_custo_total"]) / float(item["base_qty"])
                if float(item["base_qty"]) > 1e-12
                else 0.0
            )
            item["_custo_total"] -= qty * unit_cost
            item["base_qty"] -= qty
        elif tipo == "compra":
            qty = float(movimento.get("delta") or 0)
            if qty < 0:
                raise SystemExit(f"Compra com delta negativo em {movimento.get('id')}.")
            item["base_qty"] += qty
            item["_custo_total"] += float(movimento.get("preco_total") or 0)
            item["_compras_qty"] = float(item.get("_compras_qty", 0)) + qty
            item["_compras_preco"] = float(item.get("_compras_preco", 0)) + float(
                movimento.get("preco_total") or 0
            )
        elif tipo == "ajuste":
            delta = float(movimento.get("delta") or 0)
            unit_cost = (
                float(item["_custo_total"]) / float(item["base_qty"])
                if float(item["base_qty"]) > 1e-12
                else 0.0
            )
            item["_custo_total"] += delta * unit_cost
            item["base_qty"] += delta
        elif tipo in {"criacao", "movimento"}:
            # `criacao` já está no lote base (itens_extra); `movimento` não muda quantidade.
            pass
        else:
            raise SystemExit(f"Tipo de movimento desconhecido: {tipo!r}")

        if float(item["base_qty"]) < -1e-9:
            raise SystemExit(
                f"Estoque negativo para '{item['nome']}' após o movimento "
                f"{movimento.get('id')}."
            )
        item["base_qty"] = max(0.0, float(item["base_qty"]))

    for item in items.values():
        qty = max(0.0, float(item["base_qty"]))
        cost = float(item.get("_custo_total", 0))
        item["base_qty"] = round(qty, 9)
        item["custo_unitario"] = r2(cost / qty) if qty > 1e-12 else 0.0
        item["quantidade"] = item["base_qty"]
        item["unidade"] = item["base_unit"]
        item["quantidade_comprada"] = r2(float(item.pop("_compras_qty", qty)))
        item["unidade_comprada"] = item["base_unit"]
        item["preco_total"] = r2(float(item.pop("_compras_preco", 0)))
        item.pop("_custo_total", None)
    return items


def load_pantry_data(args: argparse.Namespace) -> tuple[
    dict[str, dict[str, Any]],
    dict[str, dict[str, Any]],
    dict[str, str],
]:
    if getattr(args, "xlsx", None):
        return load_pantry(Path(args.xlsx))
    return load_pantry_json(Path(args.dados))


def parse_qty_unit(tokens: list[str]) -> tuple[str, float, str]:
    """Acha a divisão ingrediente/quantidade/unidade no fim da lista."""
    if len(tokens) < 3:
        raise SystemExit(
            "Uso: <ingrediente> <quantidade> <unidade>. "
            "Ex.: consume arroz 2.5 kg"
        )
    unit = tokens[-1]
    qty_text = tokens[-2]
    name = " ".join(tokens[:-2]).strip()
    if not name:
        raise SystemExit("Informe o ingrediente antes da quantidade e da unidade.")
    try:
        qty = parse_money(qty_text)
    except ValueError:
        raise SystemExit(f"Quantidade inválida: '{qty_text}'.")
    if qty <= 0:
        raise SystemExit("A quantidade deve ser maior que zero.")
    return name, qty, unit


def parse_qty_unit_allow_zero(tokens: list[str]) -> tuple[str, float, str]:
    if len(tokens) < 3:
        raise SystemExit("Uso: <ingrediente> <quantidade> <unidade>.")
    unit = tokens[-1]
    qty_text = tokens[-2]
    name = " ".join(tokens[:-2]).strip()
    if not name:
        raise SystemExit("Informe o ingrediente antes da quantidade e da unidade.")
    try:
        qty = parse_money(qty_text)
    except ValueError:
        raise SystemExit(f"Quantidade inválida: '{qty_text}'.")
    if qty < 0:
        raise SystemExit("A quantidade não pode ser negativa.")
    return name, qty, unit


def parse_bool_null(value: str) -> bool | None:
    text = str(value).strip().lower()
    if text in {"true", "1", "sim", "yes"}:
        return True
    if text in {"false", "0", "não", "nao", "no"}:
        return False
    if text in {"null", "none", "desconhecido", ""}:
        return None
    raise argparse.ArgumentTypeError("use true, false ou null")


def resolve_numero(args: argparse.Namespace) -> str:
    numero = getattr(args, "numero", None)
    if numero:
        digits = re.sub(r"\D", "", str(numero))
        if digits:
            return digits
    config_path = getattr(args, "config", None)
    if config_path:
        try:
            data = json.loads(Path(config_path).read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            data = {}
        digits = re.sub(r"\D", "", str(data.get("numero") or ""))
        if digits:
            return digits
        return DEFAULT_NUMERO


def resolve_price_total(
    qty_base: float,
    preco_total: float | None,
    preco_unitario: float | None,
) -> float:
    if preco_total is not None and preco_unitario is not None:
        raise SystemExit("Use --preco ou --preco-unitario, não os dois.")
    if preco_total is not None:
        if preco_total <= 0:
            raise SystemExit("--preco deve ser maior que zero.")
        return r2(preco_total)
    if preco_unitario is not None:
        if preco_unitario <= 0:
            raise SystemExit("--preco-unitario deve ser maior que zero.")
        return r2(qty_base * preco_unitario)
    raise SystemExit("Informe --preco (total pago) ou --preco-unitario (preço por kg/L/un).")


def add_movement(
    state: dict[str, Any],
    tipo: str,
    item_name: str,
    qty_base: float,
    unit_base: str,
    delta: float,
    motivo: str,
    numero: str,
    preco_total: float | None = None,
    quando: str | None = None,
) -> dict[str, Any]:
    movimento = {
        "id": f"mv_{dt.datetime.now().strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:8]}",
        "data_hora": quando or now_iso(),
        "tipo": tipo,
        "ingrediente": item_name,
        "ingrediente_norm": norm(item_name),
        "quantidade": round(abs(qty_base), 9),
        "unidade": unit_base,
        "delta": round(delta, 9),
        "preco_total": round(float(preco_total), 2) if preco_total is not None else None,
        "motivo": motivo,
        "numero": numero,
        "origem": tipo,
    }
    state.setdefault("movimentos", []).append(movimento)
    return movimento


def load_pantry(xlsx: Path = DEFAULT_XLSX) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, str]]:
    """Legado: planilha com as abas 'Despensa' e 'Precos'."""
    if not xlsx.exists():
        raise SystemExit(f"Planilha não encontrada: {xlsx}")

    wb = load_workbook(xlsx, data_only=True)
    if "Despensa" not in wb.sheetnames or "Precos" not in wb.sheetnames:
        raise SystemExit("A planilha precisa das abas 'Despensa' e 'Precos'.")

    ws_stock = wb["Despensa"]
    ws_price = wb["Precos"]

    def rows(ws) -> list[tuple[str, float, str, float | None]]:
        out = []
        for row in ws.iter_rows(min_row=2, values_only=True):
            if row is None or all(v is None for v in row):
                continue
            name, qty, unit, price = (list(row) + [None] * 4)[:4]
            if name is None:
                continue
            out.append((str(name).strip(), float(qty), str(unit or "").strip(), None if price is None else float(price)))
        return out

    stock_raw = rows(ws_stock)
    price_raw = rows(ws_price)

    # Custo unitário vem da aba Precos: preço pago / quantidade comprada.
    price_by_name: dict[str, dict[str, Any]] = {}
    for name, qty, unit, price in price_raw:
        if price is None:
            continue
        base_qty, base_unit, note = _package_qty(qty, unit)
        if base_qty <= 0:
            continue
        price_by_name[norm(name)] = {
            "nome": name,
            "quantidade_comprada": qty,
            "unidade_comprada": unit,
            "preco_total": price,
            "base_qty": base_qty,
            "base_unit": base_unit,
            "custo_unitario": price / base_qty,
            "embalagem": note,
        }

    stock: dict[str, dict[str, Any]] = {}
    for name, qty, unit, _ in stock_raw:
        base_qty, base_unit, note = _package_qty(qty, unit)
        key = norm(name)
        if key in price_by_name:
            p = price_by_name[key]
            stock[key] = {
                "nome": name,
                "quantidade": qty,
                "unidade": unit,
                "quantidade_comprada": p["quantidade_comprada"],
                "unidade_comprada": p["unidade_comprada"],
                "base_qty": base_qty,
                "base_unit": base_unit,
                "custo_unitario": p["custo_unitario"],
                "preco_total": p["preco_total"],
                "embalagem": note or p["embalagem"],
            }
        else:
            stock[key] = {
                "nome": name,
                "quantidade": qty,
                "unidade": unit,
                "quantidade_comprada": None,
                "unidade_comprada": None,
                "base_qty": base_qty,
                "base_unit": base_unit,
                "custo_unitario": None,
                "preco_total": None,
                "embalagem": note,
            }

    return stock, price_by_name, ALIASES


def find_stock(name: str, stock: dict[str, dict[str, Any]], aliases: dict[str, str]) -> dict[str, Any] | None:
    key = norm(name)
    if key in stock:
        return stock[key]
    if key in aliases and aliases[key] in stock:
        return stock[aliases[key]]
    # Correspondência por containment, com preferência pelo nome mais específico.
    matches = [k for k in stock if key in k or k in key]
    if matches:
        matches.sort(key=lambda k: -len(k))
        return stock[matches[0]]
    return None


# ---------------------------------------------------------------------------
# Cálculo
# ---------------------------------------------------------------------------

def evaluate_recipe(
    recipe: dict[str, Any],
    stock: dict[str, dict[str, Any]],
    estimates: dict[str, dict[str, float]],
    aliases: dict[str, str],
    budget: float = DEFAULT_BUDGET,
) -> dict[str, Any]:
    lines: list[dict[str, Any]] = []
    cmv = 0.0
    missing_cost = 0.0
    missing_items: list[dict[str, Any]] = []

    for item in recipe.get("ingredientes", []):
        name = str(item["ingrediente"])
        qty, unit = recipe_qty(float(item["quantidade"]), item.get("unidade", "un"))
        key = norm(name)
        stock_item = find_stock(name, stock, aliases)
        estimate = estimates.get(key)

        if stock_item is not None:
            avail = float(stock_item["base_qty"])
            avail_unit = stock_item["base_unit"]
            if avail_unit != unit:
                raise SystemExit(
                    f"Unidade incompatível para '{name}': receita em {unit}, estoque em {avail_unit}."
                )
            used = min(qty, avail)
            missing_qty = max(0.0, qty - avail)
            unit_cost = float(stock_item["custo_unitario"])
            custo = qty * unit_cost
            custo_compra = missing_qty * unit_cost
            status = "ok" if missing_qty == 0 else "parcial"
            source = "despensa"
        elif estimate is not None:
            used = 0.0
            missing_qty = qty
            unit_cost = float(estimate["custo_unitario"])
            custo = qty * unit_cost
            custo_compra = custo
            status = "falta"
            source = "estimativa"
            missing_items.append(
                {
                    "ingrediente": name,
                    "quantidade": qty,
                    "unidade": unit,
                    "custo_unitario": unit_cost,
                    "custo": custo,
                }
            )
        else:
            raise SystemExit(
                f"Ingrediente sem preço na planilha e sem estimativa: '{name}'. "
                "Adicione uma estimativa em data/precos_estimados.json."
            )

        cmv += custo
        missing_cost += custo_compra
        lines.append(
            {
                "ingrediente": name,
                "quantidade": qty,
                "unidade": unit,
                "uso": used,
                "falta": missing_qty,
                "custo_unitario": unit_cost,
                "custo": custo,
                "custo_compra": custo_compra,
                "status": status,
                "origem": source,
            }
        )

    return {
        "id": recipe.get("id", recipe.get("nome", "receita")),
        "nome": recipe.get("nome", "Receita"),
        "rendimento": recipe.get("rendimento", ""),
        "fontes": recipe.get("fontes", []),
        "ingredientes": lines,
        "cmv": r2(cmv),
        "custo_compras_complementares": r2(missing_cost),
        "orçamento": budget,
        "orçamento_restante": r2(max(0.0, budget - missing_cost)),
        "orçamento_falta": r2(max(0.0, missing_cost - budget)),
        "orçamento_ok": missing_cost <= budget + 1e-9,
        "itens_faltando": missing_items,
    }


def scenarios(cmv: float, platform_fee: float = DEFAULT_FEE, extra_margins: tuple[float, ...] = ()) -> list[dict[str, Any]]:
    """Cenários com margem de lucro sobre a venda (lucro / P)."""
    net_rate = 1 - platform_fee
    specs = [
        ("equilibrio", "Ponto de equilíbrio (margem 0%)", 0.00),
        ("margem-20", "Margem de 20% sobre a venda", 0.20),
        ("margem-30", "Margem de 30% sobre a venda", 0.30),
    ]
    existentes = {round(margin, 6) for _, _, margin in specs}
    for margin in extra_margins:
        if margin <= 0 or margin >= net_rate:
            continue
        if round(margin, 6) in existentes:
            continue
        pct = int(round(margin * 100))
        specs.append((f"margem-{pct}", f"Margem de {pct}% sobre a venda", margin))
        existentes.add(round(margin, 6))
    out = []
    for key, label, margin in specs:
        # net_rate*P - CMV = margem*P  =>  P = CMV / (net_rate - margem)
        price_exact = cmv / (net_rate - margin) if margin < net_rate else float("inf")
        price = ceil_cents(price_exact)
        fee_amount = r2(price * platform_fee)
        net = r2(price - fee_amount)
        profit = r2(net - cmv)
        out.append(
            {
                "id": key,
                "rotulo": label,
                "margem_alvo": margin,
                "preco": price,
                "taxa_plataforma": fee_amount,
                "receita_liquida": net,
                "lucro": profit,
                "lucro_sobre_venda": r2(profit / price) if price else 0.0,
            }
        )
    return out


def print_evaluation(
    ev: dict[str, Any],
    show_scenarios: bool = False,
    platform_fee: float = DEFAULT_FEE,
    extra_margins: tuple[float, ...] = (),
) -> None:
    print(f"\nReceita: {ev['nome']}")
    if ev.get("rendimento"):
        print(f"Rendimento: {ev['rendimento']}")
    print("-" * 78)
    print(f"{'status':<10} {'ingrediente':<38} {'precisa':>14} {'usado':>12} {'custo':>14}")
    for item in ev["ingredientes"]:
        status = "ok" if item["status"] == "ok" else ("parcial" if item["status"] == "parcial" else "FALTA")
        print(
            f"{status:<10} {item['ingrediente'][:37]:<38} "
            f"{fmt_qty(item['quantidade'], item['unidade']):>14} "
            f"{fmt_qty(item['uso'], item['unidade']):>12} "
            f"{'R$ ' + br(item['custo']):>14}"
        )
    print("-" * 78)
    print(f"CMV do prato:                      R$ {br(ev['cmv'])}")
    print(f"Compras complementares:            R$ {br(ev['custo_compras_complementares'])}")
    print(f"Orçamento para complementos:       R$ {br(ev['orçamento'])}")
    print(f"Orçamento restante depois:         R$ {br(ev['orçamento_restante'])}")
    print(f"Orçamento: {'OK' if ev['orçamento_ok'] else 'INSUFICIENTE'}")
    if not ev["orçamento_ok"]:
        print(f"Falta para o orçamento:            R$ {br(ev.get('orçamento_falta', 0.0))}")
    if ev["itens_faltando"]:
        print("\nItens a comprar:")
        for item in ev["itens_faltando"]:
            print(
                f"  - {item['ingrediente']}: {fmt_qty(item['quantidade'], item['unidade'])} "
                f"x R$ {br(item['custo_unitario'])}/{item['unidade']} = R$ {br(item['custo'])}"
            )
    if show_scenarios:
        print_scenarios(ev["cmv"], platform_fee, extra_margins)


def print_scenarios(cmv: float, platform_fee: float = DEFAULT_FEE, extra_margins: tuple[float, ...] = ()) -> None:
    rate = f"{1 - platform_fee:.2f}".replace(".", ",")
    print(f"\nPreço de venda no delivery (taxa de {platform_fee:.0%} sobre a venda)")
    print(f"CMV = R$ {br(cmv)}")
    print(f"Fórmula: P mínimo = CMV / {rate}  |  Lucro = {rate}*P - CMV")
    print("-" * 78)
    print(f"{'cenário':<42} {'preço':>12} {f'taxa {platform_fee:.0%}':>12} {'líquido':>12} {'lucro':>12}")
    for s in scenarios(cmv, platform_fee, extra_margins):
        print(
            f"{s['rotulo'][:41]:<42} {br(s['preco']):>12} {br(s['taxa_plataforma']):>12} "
            f"{br(s['receita_liquida']):>12} {br(s['lucro']):>12}"
        )
    print("-" * 78)


def _margin_fraction(value: float | None) -> float | None:
    """Aceita 25 (pontos percentuais) ou 0.25 (decimal) e devolve 0.25."""
    if value is None:
        return None
    return value / 100.0 if value > 1 else value


def build_quote(
    ev: dict[str, Any],
    scenario_id: str,
    price_override: float | None = None,
    budget: float = DEFAULT_BUDGET,
    platform_fee: float = DEFAULT_FEE,
    margin: float | None = None,
) -> dict[str, Any]:
    margin = _margin_fraction(margin)
    if margin is not None and margin >= 1 - platform_fee:
        raise SystemExit(
            f"Margem inválida: {margin:.0%} é maior ou igual à margem máxima "
            f"({1 - platform_fee:.0%}) com taxa de {platform_fee:.0%}."
        )
    extra = (margin,) if margin is not None else ()
    if margin is not None:
        scenario_id = "equilibrio" if margin == 0 else f"margem-{int(round(margin * 100))}"
    scens = scenarios(ev["cmv"], platform_fee, extra)
    chosen = next((s for s in scens if s["id"] == scenario_id), None)
    if price_override is not None:
        chosen = {
            "id": "preco-definido",
            "rotulo": f"Preço definido pela Dona Maria (R$ {br(price_override)})",
            "margem_alvo": None,
            "preco": r2(price_override),
        }
    if chosen is None:
        raise SystemExit(
            f"Cenário desconhecido: {scenario_id}. Use: equilibrio, margem-20, margem-30 "
            "ou a margem informada (ex.: margem-25)."
        )
    fee_amount = r2(chosen["preco"] * platform_fee)
    net = r2(chosen["preco"] - fee_amount)
    profit = r2(net - ev["cmv"])
    chosen = {**chosen, "taxa_plataforma": fee_amount, "receita_liquida": net, "lucro": profit}
    return {
        "receita": ev["nome"],
        "rendimento": ev["rendimento"],
        "cmv": ev["cmv"],
        "compras_complementares": ev["custo_compras_complementares"],
        "orçamento": budget,
        "orçamento_restante": ev["orçamento_restante"],
        "orçamento_falta": ev.get("orçamento_falta", r2(max(0.0, ev["custo_compras_complementares"] - budget))),
        "orçamento_ok": ev["orçamento_ok"],
        "taxa_plataforma": platform_fee,
        "cenario": chosen,
        "ingredientes": ev["ingredientes"],
        "fontes": ev.get("fontes", []),
    }


def build_menu_evaluation(
    recipe_paths: list[str],
    stock: dict[str, dict[str, Any]],
    estimates: dict[str, dict[str, float]],
    aliases: dict[str, str],
    budget: float,
) -> dict[str, Any]:
    """Soma os ingredientes de várias receitas e compara o conjunto com a despensa."""
    recipes: list[dict[str, Any]] = []
    aggregated: dict[tuple[str, str], float] = {}
    labels: dict[tuple[str, str], str] = {}
    for raw in recipe_paths:
        path = Path(raw)
        try:
            recipe = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise SystemExit(f"Receita não encontrada: {path}")
        recipes.append(recipe)
        for item in recipe.get("ingredientes", []):
            qty, unit = recipe_qty(float(item["quantidade"]), item.get("unidade", "un"))
            key = (norm(item["ingrediente"]), unit)
            aggregated[key] = aggregated.get(key, 0.0) + qty
            labels.setdefault(key, str(item["ingrediente"]))
    menu = {
        "id": "menu",
        "nome": "Cardápio — " + " + ".join(str(r.get("nome", "Receita")) for r in recipes),
        "rendimento": " + ".join(str(r.get("rendimento", "")) for r in recipes if r.get("rendimento")),
        "fontes": [src for r in recipes for src in r.get("fontes", [])],
        "ingredientes": [
            {"ingrediente": labels[key], "quantidade": qty, "unidade": key[1]}
            for key, qty in sorted(aggregated.items(), key=lambda kv: (kv[0][0], kv[0][1]))
        ],
    }
    return evaluate_recipe(menu, stock, estimates, aliases, budget)


def write_quote(
    ev: dict[str, Any],
    scenario_id: str,
    price_override: float | None = None,
    budget: float = DEFAULT_BUDGET,
    platform_fee: float = DEFAULT_FEE,
    margin: float | None = None,
) -> Path:
    q = build_quote(ev, scenario_id, price_override, budget, platform_fee, margin)
    out_dir = ROOT / "cardapio"
    out_dir.mkdir(exist_ok=True)
    safe_id = "".join(c if c.isalnum() or c in "-_" else "-" for c in str(ev["id"])).strip("-")
    path = out_dir / f"{safe_id}-{q['cenario']['id']}.md"
    s = q["cenario"]
    rate = f"{1 - platform_fee:.2f}".replace(".", ",")
    lines = [
        f"# Cardápio — {q['receita']}",
        "",
        f"**Rendimento:** {q.get('rendimento') or '—'}  ",
        f"**CMV:** R$ {br(q['cmv'])}  ",
        f"**Compras complementares:** R$ {br(q['compras_complementares'])}  ",
        f"**Orçamento R$ {br(budget)}:** {'OK' if q['orçamento_ok'] else 'insuficiente — faltam R$ ' + br(q.get('orçamento_falta', 0.0))}",
        "",
        f"## Preço escolhido: R$ {br(s['preco'])}",
        "",
        f"- Cenário: {s['rotulo']}",
        f"- Taxa da plataforma ({platform_fee:.0%}): R$ {br(s['taxa_plataforma'])}",
        f"- Receita líquida para a Dona Maria: R$ {br(s['receita_liquida'])}",
        f"- Lucro: R$ {br(s['lucro'])}",
        "",
        "## Matemática",
        "",
        f"- CMV = soma de (quantidade usada × custo unitário) = R$ {br(q['cmv'])}",
        f"- Preço mínimo = CMV / {rate} = R$ {br(ceil_cents(ev['cmv'] / (1 - platform_fee)))}",
        f"- Receita líquida = {rate} × R$ {br(s['preco'])} = R$ {br(s['receita_liquida'])}",
        f"- Lucro = R$ {br(s['receita_liquida'])} − R$ {br(q['cmv'])} = R$ {br(s['lucro'])}",
        "",
        "## Ingredientes",
        "",
        "| Ingrediente | Quantidade | Usado | Custo unitário | Custo |",
        "|---|---:|---:|---:|---:|",
    ]
    if s.get("margem_alvo") is not None:
        m = float(s["margem_alvo"])
        lines.append(f"- Preço com margem de {m:.0%}: CMV / ({rate} − {f'{m:.2f}'.replace('.', ',')}) = R$ {br(s['preco'])}")
    for item in q["ingredientes"]:
        lines.append(
            f"| {item['ingrediente']} | {fmt_qty(item['quantidade'], item['unidade'])} | "
            f"{fmt_qty(item['uso'], item['unidade'])} | R$ {br(item['custo_unitario'])}/{item['unidade']} | "
            f"R$ {br(item['custo'])} |"
        )
    lines += ["", "## Fontes", ""]
    for src in q.get("fontes", []):
        lines.append(f"- {src}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def parse_buy_tokens(tokens: list[str]) -> tuple[str, float, str]:
    """Acha a divisão ingrediente/quantidade/unidade no fim da lista."""
    if len(tokens) < 3:
        raise SystemExit(
            "Uso: buy <ingrediente> <quantidade> <unidade>. "
            'Ex.: buy queijo mussarela 0.5 kg'
        )
    unit = tokens[-1]
    qty_text = tokens[-2]
    name = " ".join(tokens[:-2]).strip()
    if not name:
        raise SystemExit("Informe o ingrediente antes da quantidade e da unidade.")
    try:
        qty = parse_money(qty_text)
    except ValueError:
        raise SystemExit(f"Quantidade inválida: '{qty_text}'.")
    if qty <= 0:
        raise SystemExit("A quantidade deve ser maior que zero.")
    return name, qty, unit


def lookup_item(name: str, stock: dict[str, dict[str, Any]], aliases: dict[str, str]) -> dict[str, Any]:
    item = find_stock(name, stock, aliases)
    if item is None:
        close = difflib.get_close_matches(norm(name), list(stock), n=3, cutoff=0.6)
        return {
            "encontrado": False,
            "consulta": name,
            "parecidos": [stock[key]["nome"] for key in close],
        }
    return {
        "ingrediente": item["nome"],
        "encontrado": True,
        "quantidade_em_estoque": item["quantidade"],
        "unidade_estoque": item["unidade"],
        "quantidade_base": item["base_qty"],
        "unidade_base": item["base_unit"],
        "quantidade_comprada": item.get("quantidade_comprada"),
        "unidade_comprada": item.get("unidade_comprada"),
        "preco_total_pago": item.get("preco_total"),
        "custo_unitario": item["custo_unitario"],
    }


def buy_item(
    name: str,
    qty: float,
    unit: str,
    stock: dict[str, dict[str, Any]],
    aliases: dict[str, str],
    budget: float,
    already_spent: float = 0.0,
) -> dict[str, Any]:
    item = find_stock(name, stock, aliases)
    if item is None:
        close = difflib.get_close_matches(norm(name), list(stock), n=3, cutoff=0.6)
        return {
            "encontrado": False,
            "consulta": name,
            "parecidos": [stock[key]["nome"] for key in close],
        }
    if item["custo_unitario"] is None:
        return {
            "ingrediente": item["nome"],
            "encontrado": True,
            "sem_preco": True,
            "quantidade_em_estoque": item["quantidade"],
            "unidade_estoque": item["unidade"],
        }

    qty_base, unit_base = recipe_qty(float(qty), unit)
    if qty_base <= 0:
        raise SystemExit("A quantidade deve ser maior que zero.")
    if unit_base != item["base_unit"]:
        raise SystemExit(
            f"Unidade incompatível para '{item['nome']}': compra em {unit_base}, "
            f"estoque/preço em {item['base_unit']}."
        )

    if already_spent < 0:
        raise SystemExit("--ja-gastou não pode ser negativo.")
    unit_cost = float(item["custo_unitario"])
    cost = r2(qty_base * unit_cost)
    remaining_before = r2(max(0.0, budget - already_spent))
    remaining_after = r2(max(0.0, remaining_before - cost))
    return {
        "ingrediente": item["nome"],
        "encontrado": True,
        "quantidade": qty_base,
        "unidade": unit_base,
        "custo_unitario": unit_cost,
        "custo_compra": cost,
        "orçamento": budget,
        "ja_gastou": r2(already_spent),
        "restante_antes": remaining_before,
        "restante_depois": remaining_after,
        "cabe": cost <= remaining_before + 1e-9,
        "falta": r2(max(0.0, cost - remaining_before)),
        "quantidade_em_estoque": item["quantidade"],
        "unidade_estoque": item["unidade"],
    }


def print_lookup(result: dict[str, Any]) -> None:
    if not result.get("encontrado"):
        print(f"Não achei '{result['consulta']}' na despensa.")
        if result.get("parecidos"):
            print("Parecido: " + ", ".join(result["parecidos"]) + ".")
        return
    print(result["ingrediente"])
    print(f"  Estoque efetivo: {fmt_qty(result['quantidade_base'], result['unidade_base'])}")
    if result.get("quantidade_comprada") is not None:
        print(
            f"  Comprado (total registrado): {fmt_qty(result['quantidade_comprada'], result['unidade_comprada'])} "
            f"por R$ {br(result['preco_total_pago'])}"
        )
    if result.get("custo_unitario") is None:
        print("  Custo unitário: sem preço cadastrado")
    else:
        print(f"  Custo unitário: R$ {br(result['custo_unitario'])}/{result['unidade_base']}")
    print("  Movimentos/entradas: `stock history --item <ingrediente>`")


def print_buy(result: dict[str, Any]) -> None:
    if not result.get("encontrado"):
        print(f"Não achei '{result['consulta']}' na despensa.")
        if result.get("parecidos"):
            print("Parecido: " + ", ".join(result["parecidos"]) + ".")
        return
    if result.get("sem_preco"):
        print(result["ingrediente"])
        print(f"  Estoque: {fmt_qty(result['quantidade_em_estoque'], result['unidade_estoque'])}")
        print("  Não há preço cadastrado para calcular a compra.")
        return
    print(f"Compra: {result['ingrediente']} — {fmt_qty(result['quantidade'], result['unidade'])}")
    print(f"  Custo unitário: R$ {br(result['custo_unitario'])}/{result['unidade']}")
    print(f"  Custo da compra: R$ {br(result['custo_compra'])}")
    print(f"  Orçamento para complementos: R$ {br(result['orçamento'])}")
    print(f"  Já comprometido na conversa: R$ {br(result['ja_gastou'])}")
    print(f"  Restante antes: R$ {br(result['restante_antes'])}")
    print(f"  Sobra depois: R$ {br(result['restante_depois'])}")
    if result["cabe"]:
        print("  Dá para comprar: sim")
    else:
        print(f"  Dá para comprar: não — faltam R$ {br(result['falta'])}")
    print(f"  Estoque atual: {fmt_qty(result['quantidade_em_estoque'], result['unidade_estoque'])}")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def print_stock_result(result: dict[str, Any]) -> None:
    if result.get("sem_alteracao"):
        print(f"{result['ingrediente']}: já está em {fmt_qty(result['estoque_atual'], result['unidade'])}.")
        return
    tipo = result.get("tipo")
    if tipo == "consumo":
        print(f"Consumo registrado: {result['ingrediente']} — "
              f"{fmt_qty(result['quantidade'], result['unidade'])}")
        print(f"  Estoque: {fmt_qty(result['estoque_anterior'], result['unidade'])} -> "
              f"{fmt_qty(result['estoque_atual'], result['unidade'])}")
        print(f"  Custo do uso: R$ {br(result['custo_do_uso'])} "
              f"(a R$ {br(result['custo_unitario'])}/{result['unidade']})")
    elif tipo == "ajuste":
        delta = result.get("delta", 0)
        print(f"Ajuste registrado: {result['ingrediente']} — "
              f"{fmt_qty(result['quantidade'], result['unidade'])} "
              f"({'a+' if delta >= 0 else 'a-'})")
        print(f"  Estoque: {fmt_qty(result['estoque_anterior'], result['unidade'])} -> "
              f"{fmt_qty(result['estoque_atual'], result['unidade'])}")
        print(f"  Custo unitário: R$ {br(result['custo_unitario'])}/{result['unidade']}")
    elif result.get("novo"):
        print(f"Entrada registrada: {result['ingrediente']} — "
              f"{fmt_qty(result['quantidade'], result['unidade'])}")
        print(f"  Novo item: estoque {fmt_qty(result['estoque_atual'], result['unidade'])} "
              f"a R$ {br(result['custo_unitario'])}/{result['unidade']}")
    else:
        print(f"Compra registrada: {result['ingrediente']} — "
              f"{fmt_qty(result['quantidade'], result['unidade'])}")
        print(f"  Estoque: {fmt_qty(result['estoque_anterior'], result['unidade'])} -> "
              f"{fmt_qty(result['estoque_atual'], result['unidade'])}")
        print(f"  Custo adicional: R$ {br(result['custo_adicional'])}")
        print(f"  Custo unitário agora: R$ {br(result['custo_unitario_novo'])}/{result['unidade']}")
    print(f"  Movimento {result['movimento_id']} em {result['data_hora']} (número {result['numero']})")
    if result.get("aviso"):
        print(f"  Aviso: {result['aviso']}")


def load_effective(args: argparse.Namespace):
    base_stock, _prices, aliases = load_pantry_data(args)
    state = load_state(Path(args.movimentos))
    return base_stock, aliases, state, build_effective_stock(base_stock, state)


def cmd_stock_consume(args: argparse.Namespace) -> None:
    numero = resolve_numero(args)
    _base, aliases, state, stock = load_effective(args)
    name, qty, unit = parse_qty_unit(args.tokens)
    qty_base, unit_base = recipe_qty(qty, unit)
    if qty_base <= 0:
        raise SystemExit("A quantidade deve ser maior que zero.")
    item = find_stock(name, stock, aliases)
    if item is None:
        close = difflib.get_close_matches(norm(name), list(stock), n=3, cutoff=0.6)
        raise SystemExit(
            f"Não achei '{name}' na despensa."
            + (f" Parecido: {', '.join(stock[k]['nome'] for k in close)}." if close else "")
        )
    if unit_base != item["base_unit"]:
        raise SystemExit(
            f"Unidade incompatível para '{item['nome']}': consumo em {unit_base}, "
            f"estoque em {item['base_unit']}."
        )
    if qty_base > float(item["base_qty"]) + 1e-9:
        raise SystemExit(
            f"Estoque insuficiente para '{item['nome']}': tentou usar "
            f"{fmt_qty(qty_base, unit_base)}, disponível "
            f"{fmt_qty(item['base_qty'], item['base_unit'])}."
        )
    unit_cost = float(item["custo_unitario"] or 0)
    custo_uso = r2(qty_base * unit_cost)
    anterior = float(item["base_qty"])
    motivo = (args.motivo or "uso").strip() or "uso"
    movimento = add_movement(
        state, "consumo", item["nome"], qty_base, unit_base, -qty_base, motivo, numero
    )
    save_state(Path(args.movimentos), state)
    resultado = {
        "ok": True,
        "tipo": "consumo",
        "ingrediente": item["nome"],
        "quantidade": qty_base,
        "unidade": unit_base,
        "estoque_anterior": r2(anterior),
        "estoque_atual": r2(anterior - qty_base),
        "custo_unitario": unit_cost,
        "custo_do_uso": custo_uso,
        "movimento_id": movimento["id"],
        "data_hora": movimento["data_hora"],
        "numero": numero,
        "motivo": motivo,
    }
    if args.json_output:
        print(json.dumps(resultado, ensure_ascii=False, indent=2))
    else:
        print_stock_result(resultado)


def cmd_stock_restock(args: argparse.Namespace) -> None:
    numero = resolve_numero(args)
    base_stock, aliases, state, stock = load_effective(args)
    name, qty, unit = parse_qty_unit(args.tokens)
    qty_base, unit_base = recipe_qty(qty, unit)
    if qty_base <= 0:
        raise SystemExit("A quantidade deve ser maior que zero.")
    preco_total = resolve_price_total(qty_base, args.preco, args.preco_unitario)
    motivo = (args.motivo or "compra registrada").strip() or "compra registrada"
    item = find_stock(name, stock, aliases)
    if item is None:
        extra = {
            "ingrediente": name,
            "quantidade_base": qty_base,
            "unidade_base": unit_base,
            "quantidade_em_estoque": qty_base,
            "unidade_estoque": unit_base,
            "quantidade_comprada": qty_base,
            "unidade_comprada": unit,
            "preco_total_pago": preco_total,
            "unidade_base": unit_base,
            "custo_unitario": r2(preco_total / qty_base),
            "origem": "restock",
        }
        state.setdefault("itens_extra", []).append(extra)
        movimento = add_movement(
            state, "criacao", name, qty_base, unit_base, 0, motivo, numero,
            preco_total=preco_total,
        )
        save_state(Path(args.movimentos), state)
        resultado = {
            "ok": True,
            "novo": True,
            "tipo": "compra",
            "ingrediente": name,
            "quantidade": qty_base,
            "unidade": unit_base,
            "estoque_anterior": 0.0,
            "estoque_atual": r2(qty_base),
            "custo_adicional": preco_total,
            "custo_unitario": r2(preco_total / qty_base),
            "custo_unitario_novo": r2(preco_total / qty_base),
            "movimento_id": movimento["id"],
            "data_hora": movimento["data_hora"],
            "numero": numero,
            "motivo": motivo,
        }
    else:
        if unit_base != item["base_unit"]:
            raise SystemExit(
                f"Unidade incompatível para '{item['nome']}': compra em {unit_base}, "
                f"estoque/preço em {item['base_unit']}."
            )
        anterior = float(item["base_qty"])
        custo_anterior = float(item["custo_unitario"] or 0)
        movimento = add_movement(
            state, "compra", item["nome"], qty_base, unit_base, qty_base, motivo,
            numero, preco_total=preco_total,
        )
        save_state(Path(args.movimentos), state)
        state_after = load_state(Path(args.movimentos))
        stock_after = build_effective_stock(base_stock, state_after)
        item_after = stock_after[norm(item["nome"])]
        aviso = None
        if anterior > 0 and custo_anterior == 0:
            aviso = (
                "O item já tinha estoque sem preço cadastrado; o custo unitário "
                "agora é a média da compra nova com o estoque existente."
            )
        resultado = {
            "ok": True,
            "novo": False,
            "tipo": "compra",
            "ingrediente": item["nome"],
            "quantidade": qty_base,
            "unidade": unit_base,
            "estoque_anterior": r2(anterior),
            "estoque_atual": r2(float(item_after["base_qty"])),
            "custo_adicional": preco_total,
            "custo_unitario": custo_anterior,
            "custo_unitario_novo": float(item_after["custo_unitario"]),
            "movimento_id": movimento["id"],
            "data_hora": movimento["data_hora"],
            "numero": numero,
            "motivo": motivo,
            "aviso": aviso,
        }
    if args.json_output:
        print(json.dumps(resultado, ensure_ascii=False, indent=2))
    else:
        print_stock_result(resultado)


def cmd_stock_adjust(args: argparse.Namespace) -> None:
    numero = resolve_numero(args)
    base_stock, aliases, state, stock = load_effective(args)
    name, qty, unit = parse_qty_unit_allow_zero(args.tokens)
    target_base, target_unit = recipe_qty(qty, unit)
    if target_base < 0:
        raise SystemExit("A quantidade não pode ser negativa.")
    item = find_stock(name, stock, aliases)
    if item is None:
        raise SystemExit(f"Não achei '{name}' na despensa para ajustar.")
    if target_unit != item["base_unit"]:
        raise SystemExit(
            f"Unidade incompatível para '{item['nome']}': contagem em {target_unit}, "
            f"estoque em {item['base_unit']}."
        )
    atual = float(item["base_qty"])
    delta = r2(target_base - atual)
    if abs(delta) < 1e-12:
        resultado = {
            "ok": True,
            "sem_alteracao": True,
            "tipo": "ajuste",
            "ingrediente": item["nome"],
            "quantidade": 0.0,
            "unidade": item["base_unit"],
            "estoque_anterior": r2(atual),
            "estoque_atual": r2(atual),
            "delta": 0.0,
            "custo_unitario": float(item["custo_unitario"] or 0),
            "movimento_id": None,
            "data_hora": None,
            "numero": numero,
            "motivo": args.motivo,
        }
        if args.json_output:
            print(json.dumps(resultado, ensure_ascii=False, indent=2))
        else:
            print_stock_result(resultado)
        return
    motivo = (args.motivo or "").strip()
    if not motivo:
        raise SystemExit("Informe --motivo para o ajuste (ex.: --motivo 'conta física').")
    movimento = add_movement(
        state, "ajuste", item["nome"], abs(delta), item["base_unit"], delta,
        motivo, numero,
    )
    save_state(Path(args.movimentos), state)
    state_after = load_state(Path(args.movimentos))
    stock_after = build_effective_stock(base_stock, state_after)
    item_after = stock_after[norm(item["nome"])]
    resultado = {
        "ok": True,
        "novo": False,
        "tipo": "ajuste",
        "ingrediente": item["nome"],
        "quantidade": abs(delta),
        "unidade": item["base_unit"],
        "estoque_anterior": r2(atual),
        "estoque_atual": r2(float(item_after["base_qty"])),
        "delta": delta,
        "custo_unitario": float(item_after["custo_unitario"]),
        "movimento_id": movimento["id"],
        "data_hora": movimento["data_hora"],
        "numero": numero,
        "motivo": motivo,
    }
    if args.json_output:
        print(json.dumps(resultado, ensure_ascii=False, indent=2))
    else:
        print_stock_result(resultado)


def cmd_stock_history(args: argparse.Namespace) -> None:
    state = load_state(Path(args.movimentos))
    movimentos = list(state.get("movimentos", []))
    if args.item:
        termo = norm(args.item)
        movimentos = [
            m for m in movimentos
            if termo == norm(str(m.get("ingrediente", "")))
            or termo in norm(str(m.get("ingrediente", "")))
            or norm(str(m.get("ingrediente", ""))) in termo
        ]
    if args.numero:
        numero = re.sub(r"\D", "", str(args.numero))
        movimentos = [m for m in movimentos if str(m.get("numero", "")) == numero]
    if args.json_output:
        print(json.dumps({"movimentos": movimentos}, ensure_ascii=False, indent=2))
        return
    print(f"Movimentos de estoque ({len(movimentos)})")
    if not movimentos:
        print("Nenhum movimento registrado.")
        return
    print(f"{'data/hora':<20} {'tipo':<10} {'ingrediente':<34} {'quantidade':>14} {'preço':>12}  motivo")
    print("-" * 110)
    for m in movimentos:
        preco = m.get("preco_total")
        preco_txt = f"R$ {br(float(preco))}" if preco is not None else "-"
        print(
            f"{str(m.get('data_hora', ''))[:19]:<20} {str(m.get('tipo', '')):<10} "
            f"{str(m.get('ingrediente', ''))[:33]:<34} "
            f"{fmt_qty(float(m.get('quantidade') or 0), str(m.get('unidade') or 'kg')):>14} "
            f"{preco_txt:>12}  {m.get('motivo', '')}"
        )


def _client_config_path(args: argparse.Namespace) -> Path:
    if getattr(args, "config", None):
        return Path(args.config)
    if getattr(args, "numero", None):
        return Path(args.base_dir) / "numeros" / args.numero / "config.json"
    return DEFAULT_CONFIG


def _load_client_config(args: argparse.Namespace) -> tuple[Path, dict[str, Any]]:
    path = _client_config_path(args)
    if not path.exists():
        raise SystemExit(f"config.json não encontrado: {path}")
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SystemExit(f"config.json inválido em {path}: {exc}")
    if not isinstance(config, dict):
        raise SystemExit(f"config.json deve ser um objeto: {path}")
    numero = re.sub(r"\D", "", str(config.get("numero") or ""))
    args_numero = getattr(args, "numero", None)
    if args_numero:
        args_digits = re.sub(r"\D", "", str(args_numero))
        if numero and args_digits and numero != args_digits:
            raise SystemExit(
                f"O config de {path} pertence ao cliente {numero}, não a {args_numero}."
            )
    return path, config


def _write_client_config(path: Path, config: dict[str, Any]) -> None:
    with _locked(path):
        _atomic_write_json(path, config)


def _save_client_config(
    path: Path,
    config: dict[str, Any],
    resumo: str,
    campos: list[str],
) -> None:
    append_history(config, resumo, campos)
    _write_client_config(path, config)


def cmd_cliente_equipment(args: argparse.Namespace) -> None:
    path, config = _load_client_config(args)
    equipment = config.setdefault("dados", {}).setdefault("equipamentos", {})
    equipment[args.item] = args.value
    valor = "desconhecido" if args.value is None else ("sim" if args.value else "não")
    _save_client_config(
        path, config,
        f"Perfil: equipamento '{args.item}' = {valor}",
        [f"dados.equipamentos.{args.item}"],
    )
    print(f"Equipamento '{args.item}' atualizado: {valor}.")


def cmd_cliente_skill(args: argparse.Namespace) -> None:
    path, config = _load_client_config(args)
    skills = config.setdefault("dados", {}).setdefault("habilidades", {})
    skills[args.item] = args.value
    valor = "desconhecido" if args.value is None else ("sim" if args.value else "não")
    _save_client_config(
        path, config,
        f"Perfil: habilidade '{args.item}' = {valor}",
        [f"dados.habilidades.{args.item}"],
    )
    print(f"Habilidade '{args.item}' atualizada: {valor}.")


def cmd_cliente_budget(args: argparse.Namespace) -> None:
    path, config = _load_client_config(args)
    try:
        value = float(str(args.value).replace(",", "."))
    except (TypeError, ValueError):
        raise SystemExit("Valor de orçamento inválido.")
    if value < 0:
        raise SystemExit("O orçamento não pode ser negativo.")
    args.value = value
    negocio = config.setdefault("negocio", {})
    negocio["orcamento_complementos"] = value
    if "orcamento_complementos" in config:
        config["orcamento_complementos"] = value
    _save_client_config(
        path, config,
        f"Orçamento de complementos atualizado para R$ {br(value)}",
        ["negocio.orcamento_complementos"],
    )
    print(f"Orçamento de complementos: R$ {br(value)}.")


def cmd_cliente_observation(args: argparse.Namespace) -> None:
    path, config = _load_client_config(args)
    observacoes = config.setdefault("dados", {}).setdefault("observacoes", [])
    if args.texto in observacoes:
        print("Observação já registrada.")
        return
    observacoes.append(args.texto)
    _save_client_config(
        path, config,
        f"Observação adicionada: {args.texto}",
        ["dados.observacoes"],
    )
    print("Observação registrada.")


def cmd_cliente_history(args: argparse.Namespace) -> None:
    path, config = _load_client_config(args)
    history = config.setdefault("historico", [])
    history.append(
        {
            "data": dt.date.today().isoformat(),
            "resumo": args.texto,
            "campos": ["historico"],
        }
    )
    _write_client_config(path, config)
    print("Histórico atualizado.")


def cmd_cliente_pending(args: argparse.Namespace) -> None:
    path, config = _load_client_config(args)
    pendencias = config.setdefault("pendencias", [])
    if args.add is not None:
        if args.add in pendencias:
            print("Pendência já registrada.")
            return
        pendencias.append(args.add)
        resumo = f"Pendência adicionada: {args.add}"
    else:
        if args.remove not in pendencias:
            print("Pendência não encontrada.")
            return
        pendencias.remove(args.remove)
        resumo = f"Pendência removida: {args.remove}"
    _save_client_config(path, config, resumo, ["pendencias"])
    print("Pendências atualizadas.")


def cmd_cliente_pedido(args: argparse.Namespace) -> None:
    path, config = _load_client_config(args)
    pedidos = config.setdefault("dados", {}).setdefault("pedidos", [])
    entry = {
        "data": dt.date.today().isoformat(),
        "prato": args.prato,
        "preco": args.preco,
        "quantidade": args.quantidade,
        "status": args.status,
    }
    pedidos.append(entry)
    _save_client_config(
        path, config,
        f"Pedido/menu: {args.prato} — R$ {br(args.preco) if args.preco is not None else 'sem preço'} "
        f"x {fmt_qty(args.quantidade, 'un')} ({args.status})",
        ["dados.pedidos"],
    )
    print("Pedido/referência registrada.")


def cmd_cliente_profile(args: argparse.Namespace) -> None:
    path, config = _load_client_config(args)
    base = config.get("base") or {"nome": "Dona Maria", "negocio": "Sabor da Maria"}
    dados = config.get("dados") or {}
    negocio = config.get("negocio") or {}
    budget = negocio.get("orcamento_complementos", config.get("orcamento_complementos", 0))
    fee = negocio.get("taxa_plataforma", config.get("taxa_plataforma", 0))
    if args.json_output:
        print(json.dumps(config, ensure_ascii=False, indent=2))
        return
    print(f"Perfil: {base.get('nome', '?')} / {base.get('negocio', '?')}")
    print(f"Status: {config.get('status', '?')}")
    print(f"Orçamento: R$ {br(float(budget))}")
    print(f"Taxa: {float(fee):.0%}")
    print(f"Cidade: {base.get('cidade') or '—'}")
    print(f"Plataforma: {base.get('plataforma_entrega') or '—'}")
    print(f"Equipamentos: {dados.get('equipamentos') or '—'}")
    print(f"Habilidades: {dados.get('habilidades') or '—'}")
    print(f"Pendências: {len(config.get('pendencias') or [])}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Consultoria de despensa, CMV e preço — Dona Maria")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config", default=str(DEFAULT_CONFIG), help="config com orçamento e taxa (padrão: perfil da Dona Maria)")
    common.add_argument("--budget", type=parse_money, default=None, help="Substitui o orçamento do config.json")
    common.add_argument("--dados", default=str(DEFAULT_JSON), help="JSON da despensa (padrão)")
    common.add_argument("--xlsx", default=None, help="Legado: planilha com as abas Despensa e Precos")
    common.add_argument("--movimentos", default=str(DEFAULT_MOVEMENTS), help="JSON de movimentos de estoque")
    common.add_argument("--json", dest="json_output", action="store_true", help="Saída em JSON")

    sub = parser.add_subparsers(dest="cmd", required=True)

    p_inv = sub.add_parser("inventory", parents=[common], help="Mostra a despensa com custos unitários")
    p_lookup = sub.add_parser("lookup", parents=[common], help="Mostra estoque e custo unitário de um ingrediente")
    p_lookup.add_argument("ingrediente", nargs="+", help="nome do ingrediente (pode ter várias palavras)")
    p_buy = sub.add_parser("buy", parents=[common], help="Mostra o custo de comprar e se cabe no orçamento")
    p_buy.add_argument("tokens", nargs="+", help="ingrediente (várias palavras), quantidade e unidade")
    p_buy.add_argument("--ja-gastou", type=parse_money, default=0.0, help="Já comprometido nas compras da conversa")
    p_match = sub.add_parser("match", parents=[common], help="Compara uma receita com a despensa")
    p_match.add_argument("recipe")
    p_match_menu = sub.add_parser("match-menu", parents=[common], help="Compara um conjunto de receitas com a despensa")
    p_match_menu.add_argument("recipes", nargs="+", help="um ou mais arquivos de receita")
    p_price = sub.add_parser("price", parents=[common], help="Calcula CMV e cenários de preço")
    p_price.add_argument("recipe")
    p_price.add_argument("--margem", type=float, default=None, help="Margem alvo sobre a venda em pontos (ex.: 25)")
    p_quote = sub.add_parser("quote", parents=[common], help="Gera um resumo de preço escolhido")
    p_quote.add_argument("recipe")
    p_quote.add_argument("--scenario", default="margem-20")
    p_quote.add_argument("--price", type=parse_money, default=None)
    p_quote.add_argument("--margem", type=float, default=None, help="Margem alvo sobre a venda em pontos (ex.: 25)")

    p_stock = sub.add_parser("stock", help="Registra movimentos de estoque (consumo, compra, ajuste)")
    p_stock_sub = p_stock.add_subparsers(dest="stock_cmd", required=True)

    p_consume = p_stock_sub.add_parser("consume", parents=[common], help="Descrega quantidade usada do estoque")
    p_consume.add_argument("tokens", nargs="+", help="ingrediente, quantidade e unidade")
    p_consume.add_argument("--motivo", default="uso", help="Motivo do uso (entra no histórico)")
    p_consume.add_argument("--numero", default=None, help="Número do cliente (opcional; padrão: Dona Maria)")

    p_restock = p_stock_sub.add_parser("restock", parents=[common], help="Registra compra/entrada de estoque")
    p_restock.add_argument("tokens", nargs="+", help="ingrediente, quantidade e unidade")
    p_restock.add_argument("--preco", type=parse_money, default=None, help="Preço total pago pela quantidade")
    p_restock.add_argument("--preco-unitario", type=parse_money, default=None, help="Preço por kg/L/un")
    p_restock.add_argument("--motivo", default="compra registrada", help="Motivo da entrada")
    p_restock.add_argument("--numero", default=None, help="Número do cliente (opcional; padrão: Dona Maria)")

    p_adjust = p_stock_sub.add_parser("adjust", parents=[common], help="Corrige a contagem para uma quantidade absoluta")
    p_adjust.add_argument("tokens", nargs="+", help="ingrediente, quantidade final e unidade")
    p_adjust.add_argument("--motivo", required=True, help="Motivo do ajuste (ex.: conta física)")
    p_adjust.add_argument("--numero", default=None, help="Número do cliente (opcional; padrão: Dona Maria)")

    p_history = p_stock_sub.add_parser("history", parents=[common], help="Mostra o histórico de movimentos")
    p_history.add_argument("--item", default=None, help="Filtrar por ingrediente")
    p_history.add_argument("--numero", default=None, help="Filtrar por número do cliente (opcional)")

    client_common = argparse.ArgumentParser(add_help=False)
    client_common.add_argument("--numero", default=None, help="Número do cliente (opcional; padrão: Dona Maria)")
    client_common.add_argument("--config", default=None, help="Caminho do config.json (padrão: perfil da Dona Maria)")
    client_common.add_argument("--base-dir", default=str(ROOT), help="Raiz dos perfis (padrão: repositório)")
    client_common.add_argument("--json", dest="json_output", action="store_true", help="Saída em JSON")

    p_cliente = sub.add_parser("cliente", help="Atualiza dados do cliente (perfil, orçamento, histórico)")
    p_cliente_sub = p_cliente.add_subparsers(dest="cliente_cmd", required=True)

    p_c_profile = p_cliente_sub.add_parser("profile", parents=[client_common], help="Mostra o perfil da cliente")
    p_c_equip = p_cliente_sub.add_parser("equipment", parents=[client_common], help="Define um equipamento do perfil")
    p_c_equip.add_argument("--item", required=True, help="Chave, ex.: forno, fogao_bocas")
    p_c_equip.add_argument("--value", required=True, type=parse_bool_null, help="true, false ou null")

    p_c_skill = p_cliente_sub.add_parser("skill", parents=[client_common], help="Define uma habilidade do perfil")
    p_c_skill.add_argument("--item", required=True, help="Chave, ex.: massa_fresca, bechamel")
    p_c_skill.add_argument("--value", required=True, type=parse_bool_null, help="true, false ou null")

    p_c_budget = p_cliente_sub.add_parser("budget", parents=[client_common], help="Define o orçamento de complementos")
    p_c_budget.add_argument("--value", required=True, type=parse_money, help="Novo orçamento em R$")

    p_c_obs = p_cliente_sub.add_parser("observation", parents=[client_common], help="Adiciona uma observação")
    p_c_obs.add_argument("--texto", required=True)

    p_c_hist = p_cliente_sub.add_parser("history", parents=[client_common], help="Adiciona uma entrada de histórico")
    p_c_hist.add_argument("--texto", required=True)

    p_c_pending = p_cliente_sub.add_parser("pending", parents=[client_common], help="Adiciona/remove pendência")
    p_c_pending_group = p_c_pending.add_mutually_exclusive_group(required=True)
    p_c_pending_group.add_argument("--add", default=None)
    p_c_pending_group.add_argument("--remove", default=None)

    p_c_pedido = p_cliente_sub.add_parser("pedido", parents=[client_common], help="Registra um pedido/referência de cardápio")
    p_c_pedido.add_argument("--prato", required=True)
    p_c_pedido.add_argument("--preco", type=parse_money, default=None)
    p_c_pedido.add_argument("--quantidade", type=float, default=1.0)
    p_c_pedido.add_argument("--status", default="confirmado")

    args = parser.parse_args()

    if args.cmd == "stock":
        if args.stock_cmd == "consume":
            cmd_stock_consume(args)
        elif args.stock_cmd == "restock":
            cmd_stock_restock(args)
        elif args.stock_cmd == "adjust":
            cmd_stock_adjust(args)
        elif args.stock_cmd == "history":
            cmd_stock_history(args)
        return

    if args.cmd == "cliente":
        if args.cliente_cmd == "profile":
            cmd_cliente_profile(args)
        elif args.cliente_cmd == "equipment":
            cmd_cliente_equipment(args)
        elif args.cliente_cmd == "skill":
            cmd_cliente_skill(args)
        elif args.cliente_cmd == "budget":
            cmd_cliente_budget(args)
        elif args.cliente_cmd == "observation":
            cmd_cliente_observation(args)
        elif args.cliente_cmd == "history":
            cmd_cliente_history(args)
        elif args.cliente_cmd == "pending":
            cmd_cliente_pending(args)
        elif args.cliente_cmd == "pedido":
            cmd_cliente_pedido(args)
        return

    if args.xlsx and args.dados != str(DEFAULT_JSON):
        raise SystemExit("Use --xlsx ou --dados, não os dois.")
    budget, platform_fee = load_config(Path(args.config))
    if args.budget is not None:
        budget = float(args.budget)

    if args.xlsx:
        stock, prices, aliases = load_pantry(Path(args.xlsx))
    else:
        stock, prices, aliases = load_pantry_json(Path(args.dados))
    state = load_state(Path(args.movimentos))
    stock = build_effective_stock(stock, state)

    estimates = load_estimates()

    if args.cmd == "match-menu":
        ev = build_menu_evaluation(args.recipes, stock, estimates, aliases, budget)
        if args.json_output:
            print(json.dumps(ev, ensure_ascii=False, indent=2))
        else:
            print(f"\nCardápio: {ev['nome']}")
            print_evaluation(ev, show_scenarios=False, platform_fee=platform_fee)
        return

    if args.cmd == "inventory":
        if args.json_output:
            print(json.dumps({
                "origem": args.xlsx or args.dados,
                "movimentos": args.movimentos,
                "quantidade_movimentos": len(state.get("movimentos", [])),
                "orçamento": budget,
                "taxa_plataforma": platform_fee,
                "itens": [
                    {
                        "ingrediente": item["nome"],
                        "quantidade_em_estoque": item["quantidade"],
                        "unidade_estoque": item["unidade"],
                        "quantidade_base": item["base_qty"],
                        "unidade_base": item["base_unit"],
                        "custo_unitario": item["custo_unitario"],
                        "preco_total_pago": item["preco_total"],
                    }
                    for key, item in sorted(stock.items(), key=lambda kv: kv[1]["nome"].lower())
                ],
            }, ensure_ascii=False, indent=2))
            return
        movimentos = len(state.get("movimentos", []))
        print(f"Despensa efetiva ({len(stock)} itens; {movimentos} movimento{'s' if movimentos != 1 else ''})")
        print(f"Orçamento para complementos: R$ {br(budget)} (" + ("perfil da Dona Maria" if Path(args.config).resolve() == DEFAULT_CONFIG.resolve() else Path(args.config).name) + ")")
        print(f"{'ingrediente':<40} {'estoque':>16} {'custo unit.':>16}")
        for key, item in sorted(stock.items(), key=lambda kv: kv[1]["nome"].lower()):
            custo = (
                f"R$ {br(item['custo_unitario'])}/{item['base_unit']}"
                if item["custo_unitario"] is not None
                else "sem preço"
            )
            print(
                f"{item['nome'][:39]:<40} "
                f"{fmt_qty(item['base_qty'], item['base_unit']):>16} {custo:>16}"
            )
        return

    if args.cmd == "lookup":
        result = lookup_item(" ".join(args.ingrediente), stock, aliases)
        if args.json_output:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print_lookup(result)
        return

    if args.cmd == "buy":
        name, qty, unit = parse_buy_tokens(args.tokens)
        result = buy_item(name, qty, unit, stock, aliases, budget, args.ja_gastou)
        if args.json_output:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print_buy(result)
        return

    recipe = json.loads(Path(args.recipe).read_text(encoding="utf-8"))
    ev = evaluate_recipe(recipe, stock, estimates, aliases, budget)
    margin = _margin_fraction(getattr(args, "margem", None))
    extra_margins = (margin,) if margin is not None else ()

    if args.cmd == "match":
        if args.json_output:
            print(json.dumps(ev, ensure_ascii=False, indent=2))
        else:
            print_evaluation(ev, show_scenarios=False, platform_fee=platform_fee)
    elif args.cmd == "price":
        if args.json_output:
            print(json.dumps(ev, ensure_ascii=False, indent=2))
        else:
            print_evaluation(ev, show_scenarios=True, platform_fee=platform_fee, extra_margins=extra_margins)
    elif args.cmd == "quote":
        path = write_quote(ev, args.scenario, args.price, budget, platform_fee, margin)
        if args.json_output:
            print(json.dumps(build_quote(ev, args.scenario, args.price, budget, platform_fee, margin), ensure_ascii=False, indent=2))
        else:
            print(f"Resumo gerado: {path.relative_to(ROOT)}")
            print_evaluation(ev, show_scenarios=True, platform_fee=platform_fee, extra_margins=extra_margins)


if __name__ == "__main__":
    main()