import { act, cleanup, render } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { usePolling } from './usePolling'

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('usePolling', () => {
  it('waits for the previous request and pauses while hidden', async () => {
    vi.useFakeTimers()
    let hidden = false
    vi.spyOn(document, 'hidden', 'get').mockImplementation(() => hidden)
    let finish!: () => void
    const poll = vi.fn(() => new Promise<void>((resolve) => { finish = resolve }))
    function Poller() {
      usePolling(poll, 1000, true)
      return null
    }
    render(<Poller />)
    await act(async () => { await vi.advanceTimersByTimeAsync(1000) })
    expect(poll).toHaveBeenCalledTimes(1)
    await act(async () => { await vi.advanceTimersByTimeAsync(5000) })
    expect(poll).toHaveBeenCalledTimes(1)
    hidden = true
    act(() => { document.dispatchEvent(new Event('visibilitychange')); finish() })
    await act(async () => { await vi.advanceTimersByTimeAsync(5000) })
    expect(poll).toHaveBeenCalledTimes(1)
    hidden = false
    act(() => { document.dispatchEvent(new Event('visibilitychange')) })
    await act(async () => { await vi.advanceTimersByTimeAsync(1000) })
    expect(poll).toHaveBeenCalledTimes(2)
  })
})
