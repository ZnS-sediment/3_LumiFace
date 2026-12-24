import { test, expect } from '@playwright/test'
import { readFile } from 'node:fs/promises'
import { resolve } from 'node:path'

const root = resolve(import.meta.dirname, '../..')

test('实验逐图结果直接打开真实深度特征，保存实际维度与模型输出', async ({ page }) => {
  test.skip(process.env.LUMIFACE_TEST_DELETE_ISOLATED !== '1', '仅使用隔离测试库')
  const errors: string[] = []
  page.on('pageerror', (e) => errors.push(e.message))
  const registered = await page.request.post('/api/person/register', {
    multipart: { name: '批量特征展示参考', capture_id: 'experiment-feature-reference',
      files: { name: 'reference.png', mimeType: 'image/png', buffer: await readFile(root + '/work/astronaut.png') } },
  })
  expect(registered.status()).toBe(200)
  const personId = (await registered.json()).data.id
  let experimentId: number | undefined
  try {
    const created = await page.request.post('/api/experiment/images', {
      multipart: {
        labels: JSON.stringify({ methods: ['original'], items: [{ filename: 'query.png', person_id: null, scene: 'normal' }] }),
        files: { name: 'query.png', mimeType: 'image/png', buffer: await readFile(root + '/work/hopper.png') },
      },
    })
    expect(created.status()).toBe(200)
    experimentId = (await created.json()).data.id
    await expect.poll(async () => (await (await page.request.get('/api/experiment/' + experimentId)).json()).data.status).toBe('completed')
    await page.goto('/experiments?run=' + experimentId)
    await expect(page.getByRole('region', { name: '深度学习特征说明' })).toContainText('神经网络自动提取')
    const button = page.getByRole('button', { name: '查看深度特征', exact: true }).first()
    await expect(button).toBeEnabled()
    await expect(page.getByText('512 维 · 本次提取已保存', { exact: true })).toBeVisible()
    const response = page.waitForResponse((r) => r.url().includes('/features/') && r.request().method() === 'GET')
    await button.click()
    const returned = await response
    expect(returned.status()).toBe(200)
    const value = (await returned.json()).data
    expect(value.origin).toBe('captured')
    expect(value.deep_features.faces[0].dimensions).toBe(512)
    const dialog = page.getByRole('dialog', { name: '逐图深度特征', exact: true })
    await expect(dialog.getByText('来自本次实验推理时保存的真实特征', { exact: true })).toBeVisible()
    await expect(dialog.getByAltText('本次查询的深度特征向量图')).toHaveAttribute('src', value.deep_features.faces[0].query_map)
    await expect(dialog.getByText('512 维深度特征', { exact: true })).toBeVisible()
    await expect(dialog.locator('.el-loading-mask')).toHaveCount(0)
    await dialog.screenshot({ path: root + '/work/experiment-deep-features.png' })
    await page.setViewportSize({ width: 390, height: 844 })
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(391)
    await expect(dialog.getByRole('heading', { name: '深度学习特征提取', exact: true })).toBeVisible()
    await page.screenshot({ path: root + '/work/experiment-deep-features-mobile.png', fullPage: true })
    expect(errors).toEqual([])
  } finally {
    if (experimentId) expect((await page.request.delete('/api/experiment/' + experimentId)).status()).toBe(200)
    expect((await page.request.delete('/api/person/' + personId)).status()).toBe(200)
  }
})
