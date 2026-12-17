import type { ReactNode } from 'react'
import { CopyButton } from './CopyButton'

const INLINE_PATTERN = /(\*\*[^*]+\*\*|`[^`]+`)/g

function renderInline(text: string, keyPrefix: string): ReactNode[] {
  const parts: ReactNode[] = []
  let lastIndex = 0
  let index = 0
  let match: RegExpExecArray | null

  while ((match = INLINE_PATTERN.exec(text)) !== null) {
    if (match.index > lastIndex) {
      parts.push(text.slice(lastIndex, match.index))
    }
    const token = match[0]
    if (token.startsWith('**')) {
      parts.push(<strong key={`${keyPrefix}-${index++}`}>{token.slice(2, -2)}</strong>)
    } else {
      parts.push(
        <code key={`${keyPrefix}-${index++}`} className="rounded bg-neutral-100 px-1 py-0.5 text-[0.85em]">
          {token.slice(1, -1)}
        </code>,
      )
    }
    lastIndex = INLINE_PATTERN.lastIndex
  }
  if (lastIndex < text.length) {
    parts.push(text.slice(lastIndex))
  }
  return parts
}

type ListBuffer = { type: 'ul' | 'ol'; items: string[] } | null

/** Minimal, dependency-free renderer for the small subset of markdown used in
 * the catalog (headings, numbered/bulleted lists, bold, inline code). */
export function Markdown({ text }: { text: string }) {
  const lines = text.split('\n')
  const blocks: ReactNode[] = []
  let listBuffer: ListBuffer = null
  let paragraphBuffer: string[] = []
  let blockSeq = 0

  function nextKey(): string {
    return `b-${blockSeq++}`
  }

  function flushParagraph() {
    if (paragraphBuffer.length > 0) {
      const key = nextKey()
      blocks.push(
        <p key={key} className="mb-2 last:mb-0">
          {renderInline(paragraphBuffer.join(' '), key)}
        </p>,
      )
      paragraphBuffer = []
    }
  }

  function flushList() {
    if (listBuffer) {
      const { type, items } = listBuffer
      const key = nextKey()
      blocks.push(
        type === 'ul' ? (
          <ul key={key} className="mb-2 list-disc pl-5">
            {items.map((item, idx) => (
              <li key={idx}>{renderInline(item, `${key}-${idx}`)}</li>
            ))}
          </ul>
        ) : (
          <ol key={key} className="mb-2 list-decimal pl-5">
            {items.map((item, idx) => (
              <li key={idx}>{renderInline(item, `${key}-${idx}`)}</li>
            ))}
          </ol>
        ),
      )
      listBuffer = null
    }
  }

  lines.forEach((rawLine) => {
    const line = rawLine.trim()

    if (line === '') {
      flushParagraph()
      flushList()
      return
    }

    const headingMatch = /^#{1,4}\s+(.*)$/.exec(line)
    if (headingMatch) {
      flushParagraph()
      flushList()
      blocks.push(
        <h4 key={nextKey()} className="mb-1 mt-3 text-sm font-semibold text-neutral-800 first:mt-0">
          {headingMatch[1]}
        </h4>,
      )
      return
    }

    const orderedMatch = /^\d+\.\s+(.*)$/.exec(line)
    if (orderedMatch) {
      flushParagraph()
      if (!listBuffer || listBuffer.type !== 'ol') {
        flushList()
        listBuffer = { type: 'ol', items: [] }
      }
      listBuffer.items.push(orderedMatch[1])
      return
    }

    const bulletMatch = /^[-*]\s+(.*)$/.exec(line)
    if (bulletMatch) {
      flushParagraph()
      if (!listBuffer || listBuffer.type !== 'ul') {
        flushList()
        listBuffer = { type: 'ul', items: [] }
      }
      listBuffer.items.push(bulletMatch[1])
      return
    }

    flushList()
    paragraphBuffer.push(line)
  })

  flushParagraph()
  flushList()

  return <div className="text-sm leading-relaxed text-neutral-700">{blocks}</div>
}

// ---------------------------------------------------------------- a whole document: the conversion runbook

type ListItem = { text: string; blocks: Block[] }
type Block =
  | { kind: 'heading'; level: number; text: string }
  | { kind: 'paragraph'; text: string }
  | { kind: 'quote'; text: string }
  | { kind: 'code'; lang: string; text: string }
  | { kind: 'table'; head: string[]; rows: string[][] }
  | { kind: 'list'; ordered: boolean; start: number; items: ListItem[] }
  | { kind: 'rule' }

const FENCE_OPEN = /^(\s*)(`{3,}|~{3,})\s*([\w+-]*)\s*$/
const ORDERED = /^(\d+)\.\s+(.*)$/
const BULLET = /^[-*]\s+(.*)$/
const TABLE_RULE = /^\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$/

function cells(row: string): string[] {
  return row.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((c) => c.trim())
}

function indentOf(line: string): number {
  return line.length - line.trimStart().length
}

/** Parses the markdown the platform writes (its runbooks): headings, paragraphs, block quotes, ordered and bulleted
 * lists (a list item's indented lines and fenced blocks belong to it), tables, rules and fenced code blocks, whose text
 * is kept exactly as written, less the fence's own indentation. Raw HTML is never interpreted: it is shown as text. */
function parseMarkdown(source: string): Block[] {
  const lines = source.replace(/\r\n/g, '\n').split('\n')
  const blocks: Block[] = []
  let paragraph: string[] = []
  let list: Extract<Block, { kind: 'list' }> | null = null

  const flushParagraph = () => {
    if (paragraph.length) blocks.push({ kind: 'paragraph', text: paragraph.join(' ') })
    paragraph = []
  }
  const closeList = () => {
    list = null
  }
  const lastItem = (): ListItem | null => (list && list.items.length ? list.items[list.items.length - 1] : null)

  for (let i = 0; i < lines.length; i++) {
    const raw = lines[i]
    const line = raw.trim()
    const fence = FENCE_OPEN.exec(raw)
    if (fence) {
      const indent = fence[1].length
      const marker = fence[2]
      const body: string[] = []
      let j = i + 1
      for (; j < lines.length; j++) {
        const close = lines[j].trim()
        if (close.startsWith(marker[0].repeat(3)) && close.replace(/[`~]/g, '') === '') break
        const text = lines[j]
        body.push(indentOf(text) >= indent ? text.slice(indent) : text.trimStart())
      }
      i = j
      flushParagraph()
      const code: Block = { kind: 'code', lang: fence[3], text: body.join('\n') }
      const item = lastItem()
      if (item && indent > 0) item.blocks.push(code)
      else {
        closeList()
        blocks.push(code)
      }
      continue
    }
    if (line === '') {
      flushParagraph()
      continue
    }
    const heading = /^(#{1,6})\s+(.*)$/.exec(raw)
    if (heading) {
      flushParagraph()
      closeList()
      blocks.push({ kind: 'heading', level: heading[1].length, text: heading[2].trim() })
      continue
    }
    if (/^(-{3,}|\*{3,})$/.test(line) && indentOf(raw) === 0) {
      flushParagraph()
      closeList()
      blocks.push({ kind: 'rule' })
      continue
    }
    if (line.startsWith('|') && i + 1 < lines.length && TABLE_RULE.test(lines[i + 1].trim())) {
      flushParagraph()
      closeList()
      const head = cells(line)
      const rows: string[][] = []
      let j = i + 2
      for (; j < lines.length && lines[j].trim().startsWith('|'); j++) rows.push(cells(lines[j]))
      i = j - 1
      blocks.push({ kind: 'table', head, rows })
      continue
    }
    if (line.startsWith('>') && indentOf(raw) === 0) {
      flushParagraph()
      closeList()
      const quoted = [line.replace(/^>\s?/, '')]
      while (i + 1 < lines.length && lines[i + 1].trim().startsWith('>')) quoted.push(lines[++i].trim().replace(/^>\s?/, ''))
      blocks.push({ kind: 'quote', text: quoted.join(' ') })
      continue
    }
    const ordered = indentOf(raw) < 2 ? ORDERED.exec(line) : null
    const bullet = indentOf(raw) < 2 ? BULLET.exec(line) : null
    if (ordered || bullet) {
      flushParagraph()
      const isOrdered = !!ordered
      const current = list as Extract<Block, { kind: 'list' }> | null
      if (!current || current.ordered !== isOrdered) {
        list = { kind: 'list', ordered: isOrdered, start: ordered ? Number(ordered[1]) : 1, items: [] }
        blocks.push(list)
      }
      list!.items.push({ text: ordered ? ordered[2] : bullet![1], blocks: [] })
      continue
    }
    const item = lastItem()
    if (item && indentOf(raw) >= 2) {
      // A list item's continuation: its own text, or a paragraph after a block it holds.
      if (item.blocks.length === 0) item.text += ` ${line}`
      else item.blocks.push({ kind: 'paragraph', text: line })
      continue
    }
    closeList()
    paragraph.push(line)
  }
  flushParagraph()
  return blocks
}

const HEADING_STYLE = [
  'mt-4 text-base font-semibold text-neutral-900 first:mt-0',
  'mt-4 border-b border-neutral-200 pb-0.5 text-sm font-semibold text-neutral-900 first:mt-0',
  'mt-3 text-sm font-semibold text-neutral-800 first:mt-0',
  'mt-2 text-xs font-semibold text-neutral-800 first:mt-0',
]

function CodeBlock({ lang, text }: { lang: string; text: string }) {
  return (
    <div className="relative my-2" data-testid="markdown-code">
      <div className="absolute right-1 top-1">
        <CopyButton value={text} label={lang === 'text' ? 'Copy message' : 'Copy command'} icon />
      </div>
      <pre className="overflow-auto whitespace-pre-wrap break-words rounded border border-neutral-200 bg-neutral-50 p-2 pr-16 font-mono text-[11px] leading-snug text-neutral-800">
        <code data-lang={lang || undefined}>{text}</code>
      </pre>
    </div>
  )
}

function renderBlocks(blocks: Block[], prefix: string): ReactNode[] {
  return blocks.map((block, n) => {
    const key = `${prefix}-${n}`
    switch (block.kind) {
      case 'heading': {
        const Tag = (['h2', 'h3', 'h4', 'h5', 'h6', 'h6'] as const)[block.level - 1]
        return <Tag key={key} className={HEADING_STYLE[Math.min(block.level, 4) - 1]}>{renderInline(block.text, key)}</Tag>
      }
      case 'paragraph':
        return <p key={key} className="my-1.5">{renderInline(block.text, key)}</p>
      case 'quote':
        return (
          <blockquote key={key} className="my-1.5 border-l-2 border-neutral-300 pl-2 text-neutral-600">
            {renderInline(block.text, key)}
          </blockquote>
        )
      case 'code':
        return <CodeBlock key={key} lang={block.lang} text={block.text} />
      case 'rule':
        return <hr key={key} className="my-3 border-neutral-200" />
      case 'table':
        return (
          <div key={key} className="my-2 overflow-x-auto">
            <table className="w-full border-collapse text-left text-[11px]">
              <thead>
                <tr>
                  {block.head.map((c, k) => (
                    <th key={k} className="border border-neutral-200 bg-neutral-50 px-1.5 py-1 font-semibold">{renderInline(c, `${key}-h${k}`)}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {block.rows.map((row, r) => (
                  <tr key={r}>
                    {row.map((c, k) => (
                      <td key={k} className="border border-neutral-200 px-1.5 py-1 align-top">{renderInline(c, `${key}-${r}-${k}`)}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )
      case 'list': {
        const items = block.items.map((item, k) => (
          <li key={k} className="my-0.5">
            {renderInline(item.text, `${key}-${k}`)}
            {renderBlocks(item.blocks, `${key}-${k}`)}
          </li>
        ))
        return block.ordered ? (
          <ol key={key} start={block.start} className="my-1.5 list-decimal pl-5">{items}</ol>
        ) : (
          <ul key={key} className="my-1.5 list-disc pl-5">{items}</ul>
        )
      }
    }
  })
}

/** A whole markdown document, as the platform writes its runbooks: headings, lists, tables, block quotes and code
 * blocks, each code block with a copy button that copies its exact text. No raw HTML is rendered. */
export function MarkdownDocument({ text, testId }: { text: string; testId?: string }) {
  return (
    <div className="text-xs leading-relaxed text-neutral-700" data-testid={testId}>
      {renderBlocks(parseMarkdown(text), 'md')}
    </div>
  )
}
