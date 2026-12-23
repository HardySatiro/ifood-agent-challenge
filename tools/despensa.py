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

Todas as saídas são em R$ e em unidades de base (kg, L, un).
"""

from __future__ import annotations

import argparse
import difflib
import json
import math
import sys
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_JSON = ROOT / "data" / "despensa_revisada.json"
DEFAULT_CONFIG = ROOT / "config.json"
DEFAULT_XLSX = ROOT / "despensa_dona_maria.xlsx"  # legado: planilha com duas abas
DEFAULT_ESTIMATES = ROOT / "data" / "precos_estimados.json"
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

    Aceita os campos no topo ou, para pastas por número, em negocio/.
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


def scenarios(cmv: float, platform_fee: float = DEFAULT_FEE) -> list[dict[str, Any]]:
    """Cenários com margem de lucro sobre a venda (lucro / P)."""
    net_rate = 1 - platform_fee
    specs = [
        ("equilibrio", "Ponto de equilíbrio (margem 0%)", 0.00),
        ("margem-20", "Margem de 20% sobre a venda", 0.20),
        ("margem-30", "Margem de 30% sobre a venda", 0.30),
    ]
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
        print_scenarios(ev["cmv"], platform_fee)


def print_scenarios(cmv: float, platform_fee: float = DEFAULT_FEE) -> None:
    rate = f"{1 - platform_fee:.2f}".replace(".", ",")
    print(f"\nPreço de venda no delivery (taxa de {platform_fee:.0%} sobre a venda)")
    print(f"CMV = R$ {br(cmv)}")
    print(f"Fórmula: P mínimo = CMV / {rate}  |  Lucro = {rate}*P - CMV")
    print("-" * 78)
    print(f"{'cenário':<42} {'preço':>12} {f'taxa {platform_fee:.0%}':>12} {'líquido':>12} {'lucro':>12}")
    for s in scenarios(cmv, platform_fee):
        print(
            f"{s['rotulo'][:41]:<42} {br(s['preco']):>12} {br(s['taxa_plataforma']):>12} "
            f"{br(s['receita_liquida']):>12} {br(s['lucro']):>12}"
        )
    print("-" * 78)


def build_quote(
    ev: dict[str, Any],
    scenario_id: str,
    price_override: float | None = None,
    budget: float = DEFAULT_BUDGET,
    platform_fee: float = DEFAULT_FEE,
) -> dict[str, Any]:
    scens = scenarios(ev["cmv"], platform_fee)
    chosen = next((s for s in scens if s["id"] == scenario_id), None)
    if price_override is not None:
        chosen = {
            "id": "preco-definido",
            "rotulo": f"Preço definido pela Dona Maria (R$ {br(price_override)})",
            "margem_alvo": None,
            "preco": r2(price_override),
        }
    if chosen is None:
        raise SystemExit(f"Cenário desconhecido: {scenario_id}. Use: equilibrio, margem-20, margem-30.")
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


def write_quote(
    ev: dict[str, Any],
    scenario_id: str,
    price_override: float | None = None,
    budget: float = DEFAULT_BUDGET,
    platform_fee: float = DEFAULT_FEE,
) -> Path:
    q = build_quote(ev, scenario_id, price_override, budget, platform_fee)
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
    print(f"  Estoque: {fmt_qty(result['quantidade_base'], result['unidade_base'])}")
    if result.get("quantidade_comprada") is not None:
        print(
            f"  Comprado: {fmt_qty(result['quantidade_comprada'], result['unidade_comprada'])} "
            f"por R$ {br(result['preco_total_pago'])}"
        )
    if result.get("custo_unitario") is None:
        print("  Custo unitário: sem preço cadastrado")
    else:
        print(f"  Custo unitário: R$ {br(result['custo_unitario'])}/{result['unidade_base']}")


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

def main() -> None:
    parser = argparse.ArgumentParser(description="Consultoria de despensa, CMV e preço — Dona Maria")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config", default=str(DEFAULT_CONFIG), help="config.json com orçamento e taxa")
    common.add_argument("--budget", type=parse_money, default=None, help="Substitui o orçamento do config.json")
    common.add_argument("--dados", default=str(DEFAULT_JSON), help="JSON da despensa (padrão)")
    common.add_argument("--xlsx", default=None, help="Legado: planilha com as abas Despensa e Precos")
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
    p_price = sub.add_parser("price", parents=[common], help="Calcula CMV e cenários de preço")
    p_price.add_argument("recipe")
    p_quote = sub.add_parser("quote", parents=[common], help="Gera um resumo de preço escolhido")
    p_quote.add_argument("recipe")
    p_quote.add_argument("--scenario", default="margem-20")
    p_quote.add_argument("--price", type=parse_money, default=None)

    args = parser.parse_args()

    if args.xlsx and args.dados != str(DEFAULT_JSON):
        raise SystemExit("Use --xlsx ou --dados, não os dois.")
    budget, platform_fee = load_config(Path(args.config))
    if args.budget is not None:
        budget = float(args.budget)

    if args.xlsx:
        stock, prices, aliases = load_pantry(Path(args.xlsx))
    else:
        stock, prices, aliases = load_pantry_json(Path(args.dados))

    estimates = load_estimates()

    if args.cmd == "inventory":
        if args.json_output:
            print(json.dumps({
                "origem": args.xlsx or args.dados,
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
        print(f"Despensa ({len(stock)} itens)")
        print(f"Orçamento para complementos: R$ {br(budget)} ({Path(args.config).name})")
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

    if args.cmd == "match":
        if args.json_output:
            print(json.dumps(ev, ensure_ascii=False, indent=2))
        else:
            print_evaluation(ev, show_scenarios=False, platform_fee=platform_fee)
    elif args.cmd == "price":
        if args.json_output:
            print(json.dumps(ev, ensure_ascii=False, indent=2))
        else:
            print_evaluation(ev, show_scenarios=True, platform_fee=platform_fee)
    elif args.cmd == "quote":
        path = write_quote(ev, args.scenario, args.price, budget, platform_fee)
        if args.json_output:
            print(json.dumps(build_quote(ev, args.scenario, args.price, budget, platform_fee), ensure_ascii=False, indent=2))
        else:
            print(f"Resumo gerado: {path.relative_to(ROOT)}")
            print_evaluation(ev, show_scenarios=True, platform_fee=platform_fee)


if __name__ == "__main__":
    main()