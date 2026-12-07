import React from "react";
import { cn } from "../../lib/utils";

/**
 * Renders the agents' markdown documents (requirements, PRD, architecture, plans) as readable pages: headings,
 * paragraphs, lists, tables, quotes, code blocks, bold, italics, inline code and links. Builds React elements only
 * (no HTML injection); HTML comments in the source are dropped.
 */

const INLINE = /(`[^`]+`|\*\*[^*]+\*\*|__[^_]+__|\*[^*\s][^*]*\*|\[[^\]]+\]\([^)\s]+\))/g;

function inline(text: string, key: string): React.ReactNode[] {
  const out: React.ReactNode[] = [];
  let last = 0;
  let i = 0;
  for (const m of text.matchAll(INLINE)) {
    const tok = m[0];
    const at = m.index ?? 0;
    if (at > last) out.push(text.slice(last, at));
    const k = `${key}-${i++}`;
    if (tok.startsWith("`")) {
      out.push(
        <code key={k} className="px-1 py-0.5 rounded bg-brand-subtle text-[0.9em] font-mono text-brand-headline">
          {tok.slice(1, -1)}
        </code>
      );
    } else if (tok.startsWith("**") || tok.startsWith("__")) {
      out.push(
        <strong key={k} className="font-semibold text-brand-headline">
          {inline(tok.slice(2, -2), k)}
        </strong>
      );
    } else if (tok.startsWith("[")) {
      const lm = tok.match(/^\[([^\]]+)\]\(([^)\s]+)\)$/);
      const href = lm ? lm[2] : "";
      const safe = /^(https?:|mailto:|#)/i.test(href);
      out.push(
        safe ? (
          <a key={k} href={href} target="_blank" rel="noreferrer" className="text-brand-link hover:underline">
            {lm ? lm[1] : tok}
          </a>
        ) : (
          <span key={k} className="text-brand-link">{lm ? lm[1] : tok}</span>
        )
      );
    } else {
      out.push(<em key={k}>{inline(tok.slice(1, -1), k)}</em>);
    }
    last = at + tok.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

const isTableRow = (l: string) => /^\s*\|.*\|\s*$/.test(l);
const isTableSep = (l: string) => /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(l);
const cells = (l: string) =>
  l
    .trim()
    .replace(/^\|/, "")
    .replace(/\|$/, "")
    .split("|")
    .map((c) => c.trim());

export const Markdown: React.FC<{ source: string; className?: string }> = ({ source, className }) => {
  const lines = source.replace(/<!--[\s\S]*?-->/g, "").replace(/\r\n/g, "\n").split("\n");
  const blocks: React.ReactNode[] = [];
  let i = 0;
  let n = 0;
  const key = () => `b${n++}`;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      i++;
      continue;
    }

    // Fenced code
    if (trimmed.startsWith("```")) {
      const body: string[] = [];
      i++;
      while (i < lines.length && !lines[i].trim().startsWith("```")) body.push(lines[i++]);
      i++;
      blocks.push(
        <pre key={key()} className="my-3 p-3 rounded-lg bg-brand-subtle text-[12px] leading-relaxed font-mono text-brand-headline overflow-x-auto select-text">
          {body.join("\n")}
        </pre>
      );
      continue;
    }

    // Headings
    const h = trimmed.match(/^(#{1,6})\s+(.*)$/);
    if (h) {
      const level = h[1].length;
      const text = inline(h[2].replace(/\s+#+\s*$/, ""), `h${n}`);
      const cls =
        level === 1
          ? "text-xl font-extrabold mt-2 mb-3"
          : level === 2
          ? "text-base font-bold mt-6 mb-2 pb-1.5 border-b border-brand-border"
          : "text-sm font-bold mt-4 mb-1.5";
      blocks.push(
        React.createElement(`h${Math.min(level + 1, 6)}`, { key: key(), className: cn("text-brand-headline tracking-tight", cls) }, text)
      );
      i++;
      continue;
    }

    // Horizontal rule
    if (/^(-{3,}|\*{3,}|_{3,})$/.test(trimmed)) {
      blocks.push(<hr key={key()} className="my-4 border-brand-border" />);
      i++;
      continue;
    }

    // Table
    if (isTableRow(line) && i + 1 < lines.length && isTableSep(lines[i + 1])) {
      const head = cells(line);
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length && isTableRow(lines[i])) rows.push(cells(lines[i++]));
      blocks.push(
        <div key={key()} className="my-3 overflow-x-auto rounded-lg border border-brand-border">
          <table className="w-full text-[13px] border-collapse">
            <thead className="bg-brand-surface">
              <tr>
                {head.map((c, j) => (
                  <th key={j} className="text-left font-semibold text-brand-headline px-3 py-2 border-b border-brand-border align-top">
                    {inline(c, `th${n}-${j}`)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r, ri) => (
                <tr key={ri} className="border-b border-brand-border last:border-0">
                  {head.map((_, j) => (
                    <td key={j} className="px-3 py-2 text-brand-body align-top">
                      {inline(r[j] ?? "", `td${n}-${ri}-${j}`)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
      continue;
    }

    // Lists (one level; indented items are shown nested by padding)
    if (/^\s*([-*+]|\d+[.)])\s+/.test(line)) {
      const ordered = /^\s*\d+[.)]\s+/.test(line);
      const items: { text: string; indent: number }[] = [];
      while (i < lines.length && /^\s*([-*+]|\d+[.)])\s+/.test(lines[i])) {
        const m = lines[i].match(/^(\s*)([-*+]|\d+[.)])\s+(.*)$/)!;
        let text = m[3];
        i++;
        // continuation lines
        while (i < lines.length && lines[i].trim() && /^\s{2,}\S/.test(lines[i]) && !/^\s*([-*+]|\d+[.)])\s+/.test(lines[i])) {
          text += " " + lines[i++].trim();
        }
        items.push({ text, indent: m[1].length });
      }
      const Tag = ordered ? "ol" : "ul";
      blocks.push(
        <Tag key={key()} className={cn("my-2 space-y-1 text-[13px] text-brand-body", ordered ? "list-decimal" : "list-disc", "pl-5")}>
          {items.map((it, j) => {
            const box = it.text.match(/^\[( |x|X)\]\s+(.*)$/);
            return (
              <li key={j} className="leading-relaxed marker:text-brand-muted" style={it.indent ? { marginLeft: Math.min(it.indent, 8) * 6 } : undefined}>
                {box ? (
                  <span className="inline-flex items-start gap-1.5">
                    <input type="checkbox" checked={box[1].toLowerCase() === "x"} readOnly className="mt-1" />
                    <span>{inline(box[2], `li${n}-${j}`)}</span>
                  </span>
                ) : (
                  inline(it.text, `li${n}-${j}`)
                )}
              </li>
            );
          })}
        </Tag>
      );
      continue;
    }

    // Quote
    if (trimmed.startsWith(">")) {
      const body: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith(">")) body.push(lines[i++].trim().replace(/^>\s?/, ""));
      blocks.push(
        <blockquote key={key()} className="my-3 pl-3 border-l-4 border-brand-link/40 text-[13px] text-brand-body italic">
          {inline(body.join(" "), `q${n}`)}
        </blockquote>
      );
      continue;
    }

    // Paragraph: consecutive plain lines
    const para: string[] = [];
    while (
      i < lines.length &&
      lines[i].trim() &&
      !/^(#{1,6})\s+/.test(lines[i].trim()) &&
      !lines[i].trim().startsWith("```") &&
      !/^\s*([-*+]|\d+[.)])\s+/.test(lines[i]) &&
      !(isTableRow(lines[i]) && i + 1 < lines.length && isTableSep(lines[i + 1])) &&
      !lines[i].trim().startsWith(">")
    ) {
      para.push(lines[i++].trim());
    }
    if (para.length === 0) {
      // A line no rule above took (for example a lone table row): show it as text.
      para.push(lines[i++].trim());
    }
    blocks.push(
      <p key={key()} className="my-2 text-[13px] leading-relaxed text-brand-body">
        {inline(para.join(" "), `p${n}`)}
      </p>
    );
  }

  return <div className={cn("select-text", className)}>{blocks}</div>;
};

export default Markdown;
