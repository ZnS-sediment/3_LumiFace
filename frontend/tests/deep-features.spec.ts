import { test, expect } from '@playwright/test'
import { readFile } from 'node:fs/promises'
import { resolve } from 'node:path'

const root = resolve(import.meta.dirname, '../..')

test('真实网络特征展示：512维向量、查询变化、多脸切换和移动布局', async ({ page }) => {
  test.skip(process.env.LUMIFACE_TEST_DELETE_ISOLATED !== '1', '仅使用隔离测试库')
  const errors: string[] = []
  page.on('pageerror', (error) => errors.push(error.message))
  const registration = await page.request.post('/api/person/register', {
    multipart: {
      name: '深度特征演示', capture_id: 'deep-features-browser-reference',
      files: { name: 'reference.png', mimeType: 'image/png', buffer: await readFile(root + '/work/astronaut.png') },
    },
  })
  expect(registration.status()).toBe(200)
  const personId = (await registration.json()).data.id
  try {
    await page.goto('/recognition')
    async function recognize(file: string) {
      await page.getByLabel('上传图片', { exact: true }).setInputFiles(root + '/work/' + file)
      const reply = page.waitForResponse((r) => r.url().endsWith('/api/recognition/identify') && r.request().method() === 'POST')
      await page.getByRole('button', { name: '开始身份确认', exact: true }).click()
      const response = await reply
      expect(response.status()).toBe(200)
      await expect(page.locator('.el-loading-mask')).toHaveCount(0)
      return (await response.json()).data
    }
    const first = await recognize('astronaut.png')
    expect(first.confirmed).toBe(true)
    expect(first.deep_features.faces[0].dimensions).toBe(512)
    expect(first.deep_features.network).toBe('ResNet100 / ArcFace')
    const panel = page.locator('#deep-feature-panel')
    await expect(panel.getByRole('heading', { name: '深度学习特征提取', exact: true })).toBeVisible()
    await expect(panel.getByText('512 维深度特征', { exact: true })).toBeVisible()
    await expect(panel.getByAltText('本次查询的深度特征向量图')).toBeVisible()
    await expect(panel.getByAltText('主分支候选身份的深度特征模板图')).toBeVisible()
    await panel.locator('summary').click()
    await expect(panel.getByText(first.deep_features.weights_fingerprint, { exact: true })).toBeVisible()
    await expect(panel.getByText(first.deep_features.faces[0].vector_signature, { exact: true })).toBeVisible()
    await panel.screenshot({ path: root + '/work/deep-feature-panel.png' })
    await page.screenshot({ path: root + '/work/deep-feature-recognition.png', fullPage: true })
    const second = await recognize('hopper.png')
    expect(second.confirmed).toBe(false)
    expect(second.deep_features.faces[0].vector_signature).not.toBe(first.deep_features.faces[0].vector_signature)
    expect(second.deep_features.faces[0].query_map).not.toBe(first.deep_features.faces[0].query_map)
    const group = await recognize('browser-group.png')
    expect(group.deep_features.faces.length).toBe(group.faces.length)
    expect(group.deep_features.faces.length).toBeGreaterThanOrEqual(2)
    await panel.locator('.feature-toolbar .el-select').click()
    await page.getByRole('option', { name: '第 2 张人脸', exact: true }).click()
    await expect(panel.getByAltText('本次查询的深度特征向量图')).toHaveAttribute('src', group.deep_features.faces[1].query_map)
    await expect(page.locator('.el-select-dropdown:visible')).toHaveCount(0)
    await page.setViewportSize({ width: 390, height: 844 })
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(391)
    await panel.scrollIntoViewIfNeeded()
    await page.screenshot({ path: root + '/work/deep-feature-mobile.png', fullPage: true })
    expect(errors).toEqual([])
  } finally {
    expect((await page.request.delete('/api/person/' + personId)).status()).toBe(200)
  }
})
