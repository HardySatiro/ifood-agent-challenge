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
  .venv/bin/python tools/despensa.py match recipes/frango-grelhado-batatas-arroz.json
  .venv/bin/python tools/despensa.py price recipes/frango-grelhado-batatas-arroz.json
  .venv/bin/python tools/despensa.py quote recipes/frango-grelhado-batatas-arroz.json --scenario margem-20

Todas as saídas são em R$ e em unidades de base (kg, L, un).
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_XLSX = ROOT / "despensa_dona_maria.xlsx"
DEFAULT_ESTIMATES = ROOT / "data" / "precos_estimados.json"
BUDGET = 80.00
PLATFORM_FEE = 0.10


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


def load_pantry(xlsx: Path = DEFAULT_XLSX) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, str]]:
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
                "base_qty": base_qty,
                "base_unit": base_unit,
                "custo_unitario": None,
                "preco_total": None,
                "embalagem": note,
            }

    # Índice por nome normalizado + apelidos comuns.
    aliases = {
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
    return stock, price_by_name, aliases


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
        "orçamento": BUDGET,
        "orçamento_restante": r2(BUDGET - missing_cost),
        "orçamento_ok": missing_cost <= BUDGET + 1e-9,
        "itens_faltando": missing_items,
    }


def scenarios(cmv: float) -> list[dict[str, Any]]:
    """Cenários com margem de lucro sobre a venda (lucro / P)."""
    specs = [
        ("equilibrio", "Ponto de equilíbrio (margem 0%)", 0.00),
        ("margem-20", "Margem de 20% sobre a venda", 0.20),
        ("margem-30", "Margem de 30% sobre a venda", 0.30),
    ]
    out = []
    for key, label, margin in specs:
        # 0.90*P - CMV = margem*P  =>  P = CMV / (0.90 - margem)
        price_exact = cmv / (0.90 - margin) if margin < 0.90 else float("inf")
        price = ceil_cents(price_exact)
        fee = r2(price * PLATFORM_FEE)
        net = r2(price - fee)
        profit = r2(net - cmv)
        out.append(
            {
                "id": key,
                "rotulo": label,
                "margem_alvo": margin,
                "preco": price,
                "taxa_plataforma": fee,
                "receita_liquida": net,
                "lucro": profit,
                "lucro_sobre_venda": r2(profit / price) if price else 0.0,
            }
        )
    return out


def print_evaluation(ev: dict[str, Any], show_scenarios: bool = False) -> None:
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
    if ev["itens_faltando"]:
        print("\nItens a comprar:")
        for item in ev["itens_faltando"]:
            print(
                f"  - {item['ingrediente']}: {fmt_qty(item['quantidade'], item['unidade'])} "
                f"x R$ {br(item['custo_unitario'])}/{item['unidade']} = R$ {br(item['custo'])}"
            )
    if show_scenarios:
        print_scenarios(ev["cmv"])


def print_scenarios(cmv: float) -> None:
    print(f"\nPreço de venda no delivery (taxa de 10% sobre a venda)")
    print(f"CMV = R$ {br(cmv)}")
    print(f"Fórmula: P mínimo = CMV / 0,90  |  Lucro = 0,90*P - CMV")
    print("-" * 78)
    print(f"{'cenário':<42} {'preço':>12} {'taxa 10%':>12} {'líquido':>12} {'lucro':>12}")
    for s in scenarios(cmv):
        print(
            f"{s['rotulo'][:41]:<42} {br(s['preco']):>12} {br(s['taxa_plataforma']):>12} "
            f"{br(s['receita_liquida']):>12} {br(s['lucro']):>12}"
        )
    print("-" * 78)


def build_quote(ev: dict[str, Any], scenario_id: str, price_override: float | None = None) -> dict[str, Any]:
    scens = scenarios(ev["cmv"])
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
    fee = r2(chosen["preco"] * PLATFORM_FEE)
    net = r2(chosen["preco"] - fee)
    profit = r2(net - ev["cmv"])
    chosen = {**chosen, "taxa_plataforma": fee, "receita_liquida": net, "lucro": profit}
    return {
        "receita": ev["nome"],
        "rendimento": ev["rendimento"],
        "cmv": ev["cmv"],
        "compras_complementares": ev["custo_compras_complementares"],
        "orçamento_ok": ev["orçamento_ok"],
        "cenario": chosen,
        "ingredientes": ev["ingredientes"],
        "fontes": ev.get("fontes", []),
    }


def write_quote(ev: dict[str, Any], scenario_id: str, price_override: float | None = None) -> Path:
    q = build_quote(ev, scenario_id, price_override)
    out_dir = ROOT / "cardapio"
    out_dir.mkdir(exist_ok=True)
    safe_id = "".join(c if c.isalnum() or c in "-_" else "-" for c in str(ev["id"])).strip("-")
    path = out_dir / f"{safe_id}-{q['cenario']['id']}.md"
    s = q["cenario"]
    lines = [
        f"# Cardápio — {q['receita']}",
        "",
        f"**Rendimento:** {q.get('rendimento') or '—'}  ",
        f"**CMV:** R$ {br(q['cmv'])}  ",
        f"**Compras complementares:** R$ {br(q['compras_complementares'])}  ",
        f"**Orçamento R$ 80,00:** {'OK' if q['orçamento_ok'] else 'insuficiente'}",
        "",
        f"## Preço escolhido: R$ {br(s['preco'])}",
        "",
        f"- Cenário: {s['rotulo']}",
        f"- Taxa da plataforma (10%): R$ {br(s['taxa_plataforma'])}",
        f"- Receita líquida para a Dona Maria: R$ {br(s['receita_liquida'])}",
        f"- Lucro: R$ {br(s['lucro'])}",
        "",
        "## Matemática",
        "",
        f"- CMV = soma de (quantidade usada × custo unitário) = R$ {br(q['cmv'])}",
        f"- Preço mínimo = CMV / 0,90 = R$ {br(ceil_cents(ev['cmv'] / 0.90))}",
        f"- Receita líquida = 0,90 × R$ {br(s['preco'])} = R$ {br(s['receita_liquida'])}",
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


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(description="Consultoria de despensa, CMV e preço — Dona Maria")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_inv = sub.add_parser("inventory", help="Mostra a despensa com custos unitários")
    p_inv.add_argument("--xlsx", default=str(DEFAULT_XLSX))

    p_match = sub.add_parser("match", help="Compara uma receita com a despensa")
    p_match.add_argument("recipe")
    p_match.add_argument("--xlsx", default=str(DEFAULT_XLSX))

    p_price = sub.add_parser("price", help="Calcula CMV e cenários de preço")
    p_price.add_argument("recipe")
    p_price.add_argument("--xlsx", default=str(DEFAULT_XLSX))

    p_quote = sub.add_parser("quote", help="Gera um resumo de preço escolhido")
    p_quote.add_argument("recipe")
    p_quote.add_argument("--scenario", default="margem-20")
    p_quote.add_argument("--price", type=float, default=None)
    p_quote.add_argument("--xlsx", default=str(DEFAULT_XLSX))

    args = parser.parse_args()

    stock, prices, aliases = load_pantry(Path(args.xlsx))
    estimates = load_estimates()

    if args.cmd == "inventory":
        print(f"Despensa ({len(stock)} itens)\n")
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

    recipe = json.loads(Path(args.recipe).read_text(encoding="utf-8"))
    ev = evaluate_recipe(recipe, stock, estimates, aliases)

    if args.cmd == "match":
        print_evaluation(ev, show_scenarios=False)
    elif args.cmd == "price":
        print_evaluation(ev, show_scenarios=True)
    elif args.cmd == "quote":
        path = write_quote(ev, args.scenario, args.price)
        print(f"Resumo gerado: {path.relative_to(ROOT)}")
        print_evaluation(ev, show_scenarios=True)


if __name__ == "__main__":
    main()