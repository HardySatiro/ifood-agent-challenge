#!/usr/bin/env python3
"""Converte as planilhas revisadas da Dona Maria em um único JSON.

Entradas (padrão):
  despensa_dona_maria_revisado.xlsx       -> aba com o que ela tem em estoque
  despensa_precos_dona_maria_revisado.xlsx -> aba com quanto comprou e por quanto

Saída:
  data/despensa_revisada.json

O JSON guarda uma linha por ingrediente, com a quantidade em estoque, a compra,
o preço pago e o custo unitário derivado (preço pago ÷ quantidade comprada,
convertido para kg, L ou un). Isso deixa os dados fáceis de ler para o agente
e mantém a aritmética no código, não no modelo.

Uso:
  .venv/bin/python tools/convert_despensa.py
  .venv/bin/python tools/convert_despensa.py --despensa outra.xlsx --precos outra.xlsx --out outro.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from openpyxl import load_workbook

from despensa import _package_qty, norm, r2


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DESPENSA = ROOT / "despensa_dona_maria_revisado.xlsx"
DEFAULT_PRECOS = ROOT / "despensa_precos_dona_maria_revisado.xlsx"
DEFAULT_OUT = ROOT / "data" / "despensa_revisada.json"


def _header_map(ws, max_scan: int = 10) -> tuple[int, dict[str, int]]:
    """Acha a linha de cabeçalho e mapeia o texto normalizado para a coluna."""
    for row_idx in range(1, min(ws.max_row, max_scan) + 1):
        values = [ws.cell(row=row_idx, column=c).value for c in range(1, ws.max_column + 1)]
        normalized = [norm(v) if v is not None else "" for v in values]
        if "ingrediente" in normalized:
            mapping = {name: idx for idx, name in enumerate(normalized) if name}
            return row_idx, mapping
    raise SystemExit(f"Não achei a coluna 'Ingrediente' em {ws.title}.")


def _col(mapping: dict[str, int], *possible: str) -> int | None:
    for name in possible:
        if name in mapping:
            return mapping[name]
    return None


def _col_startswith(mapping: dict[str, int], *prefixes: str) -> int | None:
    for name, idx in mapping.items():
        if any(name.startswith(p) for p in prefixes):
            return idx
    return None


def _read_rows(ws, header_row: int, mapping: dict[str, int], qty_labels: tuple[str, ...]) -> list[dict]:
    qty_col = _col(mapping, *qty_labels)
    if qty_col is None:
        qty_col = _col_startswith(mapping, *(q + " " for q in qty_labels))
    unit_col = _col(mapping, "unidade")
    if unit_col is None:
        unit_col = _col_startswith(mapping, "unid")
    price_col = _col_startswith(mapping, "preco total pago")
    if qty_col is None or unit_col is None:
        raise SystemExit(f"Planilha {ws.title}: faltam colunas de quantidade ou unidade.")

    rows = []
    for row_idx in range(header_row + 1, ws.max_row + 1):
        name = ws.cell(row=row_idx, column=mapping["ingrediente"] + 1).value
        if name is None or not str(name).strip():
            continue
        qty = ws.cell(row=row_idx, column=qty_col + 1).value
        unit = ws.cell(row=row_idx, column=unit_col + 1).value
        price = ws.cell(row=row_idx, column=price_col + 1).value if price_col is not None else None
        if qty is None:
            continue
        rows.append(
            {
                "ingrediente": str(name).strip(),
                "quantidade": float(qty),
                "unidade": str(unit or "").strip(),
                "preco_total": None if price is None else float(price),
            }
        )
    return rows


def convert(despensa_path: Path, precos_path: Path, out_path: Path) -> dict:
    ws_stock = load_workbook(despensa_path, data_only=True).active
    ws_price = load_workbook(precos_path, data_only=True).active

    stock_header, stock_map = _header_map(ws_stock)
    price_header, price_map = _header_map(ws_price)

    stock_rows = _read_rows(
        ws_stock, stock_header, stock_map, ("quantidade em estoque", "quantidade")
    )
    price_rows = _read_rows(
        ws_price, price_header, price_map, ("quantidade comprada", "quantidade")
    )

    stock_by_name = {norm(r["ingrediente"]): r for r in stock_rows}
    price_by_name = {norm(r["ingrediente"]): r for r in price_rows}

    missing_price = sorted(set(stock_by_name) - set(price_by_name))
    missing_stock = sorted(set(price_by_name) - set(stock_by_name))
    if missing_price or missing_stock:
        raise SystemExit(
            "As duas planilhas não têm os mesmos ingredientes.\n"
            f"Só na despensa: {missing_price}\nSó nos preços: {missing_stock}"
        )

    itens = []
    for key, stock in stock_by_name.items():
        price = price_by_name[key]
        stock_base_qty, stock_base_unit, _ = _package_qty(stock["quantidade"], stock["unidade"])
        price_base_qty, price_base_unit, _ = _package_qty(price["quantidade"], price["unidade"])

        if stock_base_unit != price_base_unit:
            raise SystemExit(
                f"Unidade base diferente para '{stock['ingrediente']}': "
                f"estoque em {stock_base_unit}, preço em {price_base_unit}."
            )
        if price_base_qty <= 0:
            raise SystemExit(f"Quantidade comprada inválida para '{stock['ingrediente']}'.")

        itens.append(
            {
                "ingrediente": stock["ingrediente"],
                "quantidade_em_estoque": stock["quantidade"],
                "unidade_estoque": stock["unidade"],
                "quantidade_comprada": price["quantidade"],
                "unidade_comprada": price["unidade"],
                "preco_total_pago": price["preco_total"],
                "unidade_base": stock_base_unit,
                "custo_unitario": r2(price["preco_total"] / price_base_qty),
            }
        )

    resultado = {
        "origem": {
            "despensa": despensa_path.name,
            "precos": precos_path.name,
            "observacao": (
                "custo_unitario = preco_total_pago / quantidade_comprada, "
                "convertido para a unidade base (kg, L ou un)."
            ),
        },
        "moeda": "BRL",
        "ingredientes": itens,
    }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(resultado, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return resultado


def main() -> None:
    parser = argparse.ArgumentParser(description="Converte as planilhas revisadas em data/despensa_revisada.json")
    parser.add_argument("--despensa", default=str(DEFAULT_DESPENSA))
    parser.add_argument("--precos", default=str(DEFAULT_PRECOS))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    args = parser.parse_args()

    resultado = convert(Path(args.despensa), Path(args.precos), Path(args.out))
    print(f"Convertidos: {len(resultado['ingredientes'])} ingredientes")
    print(f"Saída: {Path(args.out).relative_to(ROOT)}")


if __name__ == "__main__":
    main()
