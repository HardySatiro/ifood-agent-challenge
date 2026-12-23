#!/usr/bin/env python3
"""Busca as FAQs oficiais do iFood guardadas em ifood_faqs/."""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DIR = BASE_DIR / "ifood_faqs"

SINONIMOS: dict[str, tuple[str, ...]] = {
    "reembolso": ("reembolso", "estorno", "estornos", "devolucao"),
    "estorno": ("reembolso", "estorno", "estornos", "devolucao"),
    "cancelar": ("cancelar", "cancelamento", "cancelados"),
    "comissao": ("comissao", "comissoes"),
    "plano": ("plano", "planos", "basico", "flex"),
    "repasse": ("repasse", "liquido", "faturamento"),
    "entregador": ("entregador", "entregadores", "repartidor"),
    "suporte": ("suporte", "atendimento", "ajuda"),
    "golpe": ("golpe", "fraude", "phishing"),
    "mercado": ("mercado", "supermercado"),
    "cupom": ("cupom", "cupons", "fidelidade"),
    "avaliacao": ("avaliacao", "avaliacoes", "nota"),
}


def fold(text: str) -> str:
    """Minúsculas, sem acentos, com hífens e sublinhados virando espaço."""
    out: list[str] = []
    for char in text:
        folded = unicodedata.normalize("NFKD", char)
        folded = "".join(c for c in folded if not unicodedata.combining(c)).lower()
        if not folded:
            continue
        for piece in folded.replace("-", " ").replace("_", " "):
            out.append(piece)
    return "".join(out)


def fold_with_map(text: str) -> tuple[str, list[int]]:
    """Like fold(), but maps each folded char back to the original index."""
    out: list[str] = []
    mapping: list[int] = []
    for index, char in enumerate(text):
        folded = unicodedata.normalize("NFKD", char)
        folded = "".join(c for c in folded if not unicodedata.combining(c)).lower()
        if not folded:
            continue
        for piece in folded.replace("-", " ").replace("_", " "):
            out.append(piece)
            mapping.append(index)
    return "".join(out), mapping


def _inline_list(value: str) -> list[str]:
    value = value.strip()
    if value.startswith("[") and value.endswith("]"):
        value = value[1:-1]
    return [item.strip().strip('"').strip("'") for item in value.split(",") if item.strip()]


def parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """Lê o bloco --- ... --- no começo do arquivo. Suporta strings e listas simples."""
    if not text.startswith("---"):
        return {}, text
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text
    end: int | None = None
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            end = index
            break
    if end is None:
        return {}, text

    meta: dict[str, Any] = {}
    line_index = 1
    while line_index < end:
        line = lines[line_index]
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or ":" not in line:
            line_index += 1
            continue

        key, value = line.split(":", 1)
        key = key.strip()
        value = value.strip()

        if value == "":
            items: list[str] = []
            next_index = line_index + 1
            while next_index < end and lines[next_index].startswith("  - "):
                items.append(lines[next_index][4:].strip().strip('"').strip("'"))
                next_index += 1
            meta[key] = items or ""
            line_index = next_index - 1
        elif value.startswith("[") and value.endswith("]"):
            meta[key] = _inline_list(value)
        else:
            meta[key] = value.strip('"').strip("'")
        line_index += 1

    return meta, "\n".join(lines[end + 1 :])


def load_faqs(directory: Path) -> list[dict[str, Any]]:
    faqs: list[dict[str, Any]] = []
    for path in sorted(directory.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        meta, body = parse_frontmatter(text)
        if not meta:
            continue
        tags = meta.get("tags") or []
        if isinstance(tags, str):
            tags = [tags]
        faqs.append(
            {
                "id": meta.get("id") or path.stem,
                "titulo": meta.get("titulo") or path.stem,
                "categoria": meta.get("categoria") or "",
                "tipo": meta.get("tipo") or "faq",
                "atualizado": meta.get("atualizado") or "",
                "acesso": meta.get("acesso") or "",
                "tags": tags,
                "link": meta.get("link") or "",
                "fontes": meta.get("fontes") or [],
                "arquivo": path.name,
                "body": body,
            }
        )
    return faqs


def prepare(faq: dict[str, Any]) -> None:
    faq["_title_folded"], _ = fold_with_map(faq["titulo"])
    faq["_tags_folded"], _ = fold_with_map(" ".join(faq["tags"]))
    # O H1 do corpo duplica o título; a busca e o trecho usam o corpo sem ele.
    body = re.sub(r"^\s*#\s+[^\n]*\n", "", faq["body"], count=1)
    faq["_search_body"] = body
    faq["_body_folded"], faq["_body_map"] = fold_with_map(body)
    headings: list[tuple[int, str]] = []
    for match in re.finditer(r"^(#{1,6})\s+(.*)$", faq["_search_body"], re.MULTILINE):
        headings.append((match.start(), match.group(2).strip()))
    faq["_headings"] = headings


def variants_for(word: str) -> set[str]:
    result = {word}
    result.update(SINONIMOS.get(word, ()))
    # Variantes por prefixo, para pegar plural/derivação sem buscar termos largos.
    for synonym in SINONIMOS.get(word, ()):
        if len(word) >= 4 and (synonym.startswith(word[:4]) or word.startswith(synonym[:4])):
            result.add(synonym)
    return {item for item in result if item}


def heading_for(faq: dict[str, Any], original_pos: int) -> str:
    current = "Resumo"
    for position, heading in faq["_headings"]:
        if position <= original_pos:
            current = heading
        else:
            break
    return current


def make_snippet(text: str, position: int, width: int = 360) -> str:
    if not text:
        return ""
    start = max(0, position - width // 3)
    end = min(len(text), position + (width * 2) // 3)
    while start > 0 and text[start] not in ".!\n":
        start -= 1
    while end < len(text) and text[end] not in ".!\n":
        end += 1
    snippet = text[start:end].strip()
    if start > 0:
        snippet = "…" + snippet
    if end < len(text):
        snippet = snippet + "…"
    return re.sub(r"\s+", " ", snippet)


def search_faqs(
    faqs: list[dict[str, Any]], query: str, limit: int
) -> tuple[list[dict[str, Any]], int]:
    folded_query, _ = fold_with_map(query)
    words = [word for word in re.split(r"\s+", folded_query) if word]
    phrase = " ".join(words)
    matches: list[dict[str, Any]] = []

    for faq in faqs:
        if faq.get("tipo") != "faq":
            continue
        text = faq["_body_folded"]
        candidates: list[tuple[int, int]] = []
        found_words: set[str] = set()

        phrase_pos = text.find(phrase)
        if phrase_pos >= 0:
            candidates.append((120, phrase_pos))
            found_words.update(words)

        for word in words:
            word_found = False
            for variant in variants_for(word):
                start = 0
                while True:
                    position = text.find(variant, start)
                    if position < 0:
                        break
                    candidates.append((10, position))
                    word_found = True
                    start = position + max(1, len(variant))
                    if len(candidates) > 300:
                        break
                if len(candidates) > 300:
                    break
            if word_found:
                found_words.add(word)

        if not candidates:
            # Só aparece no título ou nas tags, sem trecho no corpo.
            if any(word in faq["_title_folded"] for word in words) or any(
                word in faq["_tags_folded"] for word in words
            ):
                candidates.append((5, 0))
            else:
                continue

        local_score, best_folded_pos = max(candidates, key=lambda item: (item[0], -item[1]))
        coverage = len(found_words) / len(words) if words else 0
        score = coverage * 300 + local_score

        title_hits = sum(1 for word in words if word in faq["_title_folded"])
        score += title_hits * 20
        if any(word in faq["_tags_folded"] for word in words):
            score += 25
        for _position, heading in faq["_headings"]:
            heading_folded, _ = fold_with_map(heading)
            if any(word in heading_folded for word in words):
                score += 30
                break

        original_pos = faq["_body_map"][best_folded_pos] if best_folded_pos < len(faq["_body_map"]) else 0
        # Se o melhor match veio do título/tags e não do corpo, use o começo do corpo.
        if original_pos >= len(faq["_search_body"]):
            original_pos = 0

        matches.append(
            {
                "faq": faq,
                "score": score,
                "secao": heading_for(faq, original_pos),
                "trecho": make_snippet(faq["_search_body"], original_pos),
            }
        )

    matches.sort(key=lambda item: (-item["score"], item["faq"]["atualizado"], item["faq"]["id"]))
    total = len(matches)
    return matches[:limit], total


def format_result(item: dict[str, Any], index: int) -> str:
    faq = item["faq"]
    lines = [
        f"{index}) {faq['titulo']} — {faq['categoria']}",
        f"   Arquivo: {faq['arquivo']}",
        f"   Seção: {item['secao']}",
        f"   Trecho: {item['trecho']}",
        f"   Fonte: {faq['link']}",
    ]
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ifood_faq.py",
        description="Busca as FAQs oficiais do iFood em ifood_faqs/.",
    )
    parser.add_argument("--dir", type=Path, default=None, help="pasta das FAQs (padrão: ifood_faqs)")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--dir",
        type=Path,
        default=argparse.SUPPRESS,
        help="pasta das FAQs (padrão: ifood_faqs)",
    )
    subparsers = parser.add_subparsers(dest="cmd", required=True)

    search = subparsers.add_parser("search", parents=[common], help="busca nas FAQs")
    search.add_argument("termo", nargs="+", help="palavras ou frase para buscar")
    search.add_argument("--limit", type=int, default=10, help="número máximo de resultados (padrão: 10)")
    search.add_argument("--json", action="store_true", help="saída em JSON")

    show = subparsers.add_parser("show", parents=[common], help="mostra uma FAQ completa")
    show.add_argument("id", help="id, nome do arquivo ou título da FAQ")
    show.add_argument("--json", action="store_true", help="saída em JSON")

    list_parser = subparsers.add_parser("list", parents=[common], help="lista as FAQs")
    list_parser.add_argument("--json", action="store_true", help="saída em JSON")

    return parser


def find_faq(faqs: list[dict[str, Any]], query: str) -> dict[str, Any] | None:
    normalized = fold(query)
    exact_id = [faq for faq in faqs if faq["id"] == query or faq["arquivo"] == query]
    if exact_id:
        return exact_id[0]
    exact_title = [faq for faq in faqs if fold(faq["titulo"]) == normalized]
    if exact_title:
        return exact_title[0]
    contains = [faq for faq in faqs if normalized in fold(faq["titulo"])]
    if contains:
        return contains[0]
    return None


def command_list(faqs: list[dict[str, Any]], as_json: bool) -> int:
    if as_json:
        payload = {
            "total": len(faqs),
            "faqs": [
                {
                    "id": faq["id"],
                    "titulo": faq["titulo"],
                    "categoria": faq["categoria"],
                    "tipo": faq["tipo"],
                    "atualizado": faq["atualizado"],
                    "link": faq["link"],
                    "arquivo": faq["arquivo"],
                }
                for faq in faqs
            ],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    print(f"{'ID':<38} {'CATEGORIA':<14} {'ATUALIZADO':<12} TÍTULO")
    print("-" * 110)
    for faq in faqs:
        print(
            f"{faq['id']:<38} {faq['categoria']:<14} {faq['atualizado'] or '-':<12} {faq['titulo']}"
        )
    return 0


def command_show(faqs: list[dict[str, Any]], query: str, as_json: bool) -> int:
    faq = find_faq(faqs, query)
    if faq is None:
        print(f"FAQ não encontrada: {query}", file=sys.stderr)
        print("IDs disponíveis:", file=sys.stderr)
        for faq_item in faqs:
            print(f"  {faq_item['id']}", file=sys.stderr)
        return 1

    if as_json:
        payload = {
            "id": faq["id"],
            "titulo": faq["titulo"],
            "categoria": faq["categoria"],
            "tipo": faq["tipo"],
            "atualizado": faq["atualizado"],
            "acesso": faq["acesso"],
            "tags": faq["tags"],
            "link": faq["link"],
            "fontes": faq["fontes"],
            "arquivo": faq["arquivo"],
            "conteudo": faq["body"],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    print(f"ID: {faq['id']}")
    print(f"Título: {faq['titulo']}")
    print(f"Categoria: {faq['categoria']}")
    print(f"Atualizado: {faq['atualizado'] or '-'}")
    print(f"Fontes: {', '.join(faq['fontes']) or faq['link']}")
    print()
    print(faq["body"])
    return 0


def command_search(faqs: list[dict[str, Any]], termo: list[str], limit: int, as_json: bool) -> int:
    query = " ".join(termo)
    limit = max(1, limit)
    matches, total = search_faqs(faqs, query, limit)

    if not matches:
        print(f'Nenhum FAQ encontrado para "{query}".', file=sys.stderr)
        print("Tente termos mais curtos: suporte, reembolso, cancelar, comissao, entregador.", file=sys.stderr)
        return 1

    if as_json:
        payload = {
            "consulta": query,
            "total": total,
            "limite": limit,
            "resultados": [
                {
                    "id": item["faq"]["id"],
                    "titulo": item["faq"]["titulo"],
                    "categoria": item["faq"]["categoria"],
                    "secao": item["secao"],
                    "trecho": item["trecho"],
                    "link": item["faq"]["link"],
                    "fontes": item["faq"]["fontes"],
                    "arquivo": item["faq"]["arquivo"],
                    "atualizado": item["faq"]["atualizado"],
                }
                for item in matches
            ],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    if total > len(matches):
        print(f'Consulta: {query} ({total} resultado(s); mostrando {len(matches)})\n')
    else:
        print(f'Consulta: {query} ({total} resultado(s))\n')
    for index, item in enumerate(matches, start=1):
        print(format_result(item, index))
        print()
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    directory: Path = args.dir or DEFAULT_DIR

    if not directory.is_dir():
        print(f"Pasta não encontrada: {directory}", file=sys.stderr)
        return 2

    faqs = load_faqs(directory)
    if not faqs:
        print(f"Nenhum FAQ encontrado em {directory}", file=sys.stderr)
        return 2

    for faq in faqs:
        prepare(faq)

    if args.cmd == "list":
        return command_list(faqs, args.json)
    if args.cmd == "show":
        return command_show(faqs, args.id, args.json)
    if args.cmd == "search":
        return command_search(faqs, args.termo, args.limit, args.json)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())