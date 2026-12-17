import { expect, test } from '@playwright/test'

test('公开方法对照跟随场景切换，缺少分母时不显示虚假零值', async ({ page }) => {
  const stats = { images: 2, correct: 1, known: 2, confirmation_rate: .5, unknown_far: null, mean_ms: 4 }
  const result = { overall: stats, scenes: { mask: { ...stats, images: 1, confirmation_rate: 1, known: 1 } } }
  const delta = { overall: { confirmation_rate: .5, unknown_far: null }, scenes: { mask: { confirmation_rate: 1, unknown_far: null } } }
  const control = { ...stats, correct: 0, confirmation_rate: 0 }
  const record = {
    id: 1, name: '口罩与侧脸', status: 'completed', total: 2, progress: 2,
    config: { methods: ['robust'], comparison: { arcface: { label: '原图 ArcFace', source: 'https://arxiv.org/abs/1801.07698' } } },
    comparison: { arcface: { overall: control, scenes: { mask: { ...control, images: 1 } } } },
    summary: { robust: { ...result, vs_baseline: { arcface: delta } } },
  }
  await page.route(url => url.pathname.startsWith('/api/'), route => {
    const path = new URL(route.request().url()).pathname
    const data = path === '/api/experiment' ? [record] : path === '/api/experiment/1' ? record : []
    return route.fulfill({ json: { data } })
  })
  await page.goto('/experiments?run=1')
  const panel = page.getByRole('region', { name: '公开方法对照' })
  await expect(panel).toContainText('+50.0 个百分点')
  await expect(panel).toContainText('未知误接受率 未评估')
  await page.locator('.scene-filter .el-select__wrapper').click()
  await page.getByRole('option', { name: '戴口罩' }).click()
  await expect(panel).toContainText('+100.0 个百分点')
  await expect(panel.getByRole('link')).toHaveAttribute('href', 'https://arxiv.org/abs/1801.07698')
})
