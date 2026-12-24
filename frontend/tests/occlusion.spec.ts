import { test, expect } from '@playwright/test'
import { existsSync } from 'node:fs'
import { readFile } from 'node:fs/promises'
import { resolve } from 'node:path'

const root = resolve(import.meta.dirname, '../..')
const demo = root + '/work/occlusion-demo'

test('真实模型口罩复核显示初次分数和上半脸判定', async ({ page }) => {
  test.skip(process.env.LUMIFACE_TEST_DELETE_ISOLATED !== '1', '仅使用隔离测试库')
  test.skip(!existsSync(demo + '/gallery/JK_Rowling/reference.png'),
    '先运行 benchmark_occlusion.py --split validation --demo-dir work/occlusion-demo')
  for (const name of ['JK_Rowling', 'Ian_Thorpe']) {
    const registration = await page.request.post('/api/person/register', {
      multipart: {
        name,
        capture_id: 'occlusion-browser-' + name,
        files: {
          name: 'reference.png', mimeType: 'image/png',
          buffer: await readFile(demo + '/gallery/' + name + '/reference.png'),
        },
      },
    })
    expect(registration.status()).toBe(200)
  }
  await page.goto('/recognition')
  await page.locator('input[type=file]').setInputFiles(demo + '/query/mask/JK_Rowling/mask.png')
  const reply = page.waitForResponse((r) => r.url().endsWith('/api/recognition/identify') && r.request().method() === 'POST')
  await page.getByRole('button', { name: '开始身份确认', exact: true }).click()
  const response = await reply
  expect(response.status()).toBe(200)
  const result = (await response.json()).data
  expect(result.confirmed).toBe(true)
  expect(result.name).toBe('JK_Rowling')
  expect(result.face_matches[0].policy).toBe('upper-face-consensus-v1')
  expect(result.face_matches[0].initial_similarity).toBeLessThan(result.face_matches[0].initial_threshold)
  expect(result.similarity).toBeGreaterThanOrEqual(result.threshold)
  expect(result.threshold_policy).toBe('upper-face-consensus-v1')
  expect(JSON.stringify(result)).not.toContain('embedding')
  await expect(page.getByText('身份确认成功', { exact: true })).toBeVisible()
  await expect(page.getByText(/初次相似度/)).toBeVisible()
  await expect(page.getByText(/上半脸相似度/)).toBeVisible()
  await expect(page.locator('.el-loading-mask')).toHaveCount(0)
  await page.screenshot({ path: root + '/work/occlusion-recognition.png', fullPage: true })
})
