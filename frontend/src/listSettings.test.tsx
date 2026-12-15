import { afterEach, describe, expect, it } from 'vitest'
import { DEFAULT_LIST_PAGE, listPage, resetListPage, setListPage } from './listSettings'

afterEach(resetListPage)

describe('listSettings', () => {
  it('is 10 until the backend says otherwise', () => {
    expect(DEFAULT_LIST_PAGE).toBe(10)
    expect(listPage()).toBe(10)
  })

  it('takes the backend\'s whole number of 1 or more', () => {
    setListPage(25)
    expect(listPage()).toBe(25)
    setListPage(1)
    expect(listPage()).toBe(1)
  })

  it('ignores anything else, so a backend that does not report it leaves the default', () => {
    for (const bad of [undefined, null, 0, -3, 2.5, NaN, '20', {}]) {
      setListPage(bad)
      expect(listPage()).toBe(10)
    }
  })

  it('goes back to the default', () => {
    setListPage(40)
    resetListPage()
    expect(listPage()).toBe(10)
  })
})
