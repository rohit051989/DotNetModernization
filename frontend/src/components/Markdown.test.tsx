import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { MarkdownDocument } from './Markdown'

afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

// A runbook as the platform writes it: headings, a table, a list whose item holds an indented code block, an unindented
// message block, a block quote, CRLF line endings, and text that looks like HTML.
const RUNBOOK = [
  '# Conversion runbook — sample, conversion/1',
  '',
  '> Written by `python -m app.engine.convert prepare`.',
  '',
  '## B. Claude Code',
  '',
  '| File | What it is |',
  '|---|---|',
  '| `.claude/CLAUDE.md` | The instructions, **loaded** first. |',
  '| `.claude/settings.json` | The guardrails. |',
  '',
  '### B1. Start Claude Code at the worktree\'s root',
  '',
  '1. Mark the start, in PowerShell:',
  '',
  '   ```powershell',
  "   New-Item -ItemType File -Force -Path 'D:\\runs\\wt\\.conversion-stages\\conversion\\STARTED' | Out-Null",
  '   ```',
  '',
  '2. Open a terminal there:',
  '',
  '```powershell',
  'cd "D:\\runs\\wt"',
  'claude',
  '```',
  '',
  '3. Send this message, exactly:',
  '',
  '```text',
  'Work through the plan.',
  '  Keep this indentation, and <b>this</b> as text.',
  '```',
  '',
  'Then <script>alert(1)</script> is shown as text.',
].join('\r\n')

describe('a runbook rendered as markdown', () => {
  it('renders headings, a table, lists and code blocks', () => {
    const { container } = render(<MarkdownDocument text={RUNBOOK} />)
    expect(container.querySelector('h2')?.textContent).toBe('Conversion runbook — sample, conversion/1')
    expect(container.querySelector('h3')?.textContent).toBe('B. Claude Code')
    expect(container.querySelector('h4')?.textContent).toBe("B1. Start Claude Code at the worktree's root")
    const table = container.querySelector('table')!
    expect([...table.querySelectorAll('th')].map((c) => c.textContent)).toEqual(['File', 'What it is'])
    expect(table.querySelectorAll('tbody tr')).toHaveLength(2)
    expect(table.querySelector('tbody td code')?.textContent).toBe('.claude/CLAUDE.md')
    expect(table.querySelector('tbody td strong')?.textContent).toBe('loaded')
    expect(container.querySelector('blockquote')?.textContent).toContain('python -m app.engine.convert prepare')
    // Three code blocks, the indented one inside its list item, numbering kept across the blocks between items.
    const blocks = screen.getAllByTestId('markdown-code')
    expect(blocks).toHaveLength(3)
    expect(blocks[0].closest('li')?.textContent).toContain('Mark the start')
    expect([...container.querySelectorAll('ol')].map((o) => o.getAttribute('start'))).toEqual(['1', '3'])
  })

  it('shows HTML in it as text, never as elements', () => {
    const { container } = render(<MarkdownDocument text={RUNBOOK} />)
    expect(container.querySelector('script')).toBeNull()
    expect(container.querySelector('b')).toBeNull()
    expect(container.textContent).toContain('<script>alert(1)</script>')
    expect(container.textContent).toContain('<b>this</b>')
  })

  it('gives every code block a copy button that copies its exact text and says Copied', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
    render(<MarkdownDocument text={RUNBOOK} />)
    const blocks = screen.getAllByTestId('markdown-code')
    const expected = [
      "New-Item -ItemType File -Force -Path 'D:\\runs\\wt\\.conversion-stages\\conversion\\STARTED' | Out-Null",
      'cd "D:\\runs\\wt"\nclaude',
      'Work through the plan.\n  Keep this indentation, and <b>this</b> as text.',
    ]
    for (const [i, block] of blocks.entries()) {
      const button = block.querySelector('button')!
      expect(button.querySelector('svg')).toBeTruthy()                      // the two-overlapping-squares icon
      expect(block.querySelector('code')?.textContent).toBe(expected[i])
      await act(async () => {
        fireEvent.click(button)
      })
      expect(writeText).toHaveBeenLastCalledWith(expected[i])
      expect(button.textContent).toBe('Copied')
    }
    expect(writeText).toHaveBeenCalledTimes(3)
    expect(screen.getAllByRole('button', { name: 'Copy message' })).toHaveLength(1)
    expect(screen.getAllByRole('button', { name: 'Copy command' })).toHaveLength(2)
  })

  it('stops saying Copied after a moment', async () => {
    vi.useFakeTimers()
    Object.defineProperty(navigator, 'clipboard', { value: { writeText: vi.fn().mockResolvedValue(undefined) }, configurable: true })
    render(<MarkdownDocument text={'```text\nContinue.\n```'} />)
    const button = screen.getByRole('button', { name: 'Copy message' })
    await act(async () => {
      fireEvent.click(button)
    })
    expect(button.textContent).toBe('Copied')
    await act(async () => {
      vi.advanceTimersByTime(2000)
    })
    expect(button.textContent).toBe('')
  })
})
