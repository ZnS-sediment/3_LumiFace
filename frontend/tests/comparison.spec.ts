import { expect, test } from '@playwright/test'

test('公开方法对照跟随场景切换，缺少分母时不显示虚假零值', async ({ page }) => {
  const stats = {
    images: 2,
    correct: 1,
    known: 2,
    confirmation_rate: 0.5,
    unknown_far: null,
    mean_ms: 4,
  }
  const result = {
    overall: stats,
    scenes: { mask: { ...stats, images: 1, confirmation_rate: 1, known: 1 } },
  }
  const delta = {
    overall: { confirmation_rate: 0.5, unknown_far: null },
    scenes: { mask: { confirmation_rate: 1, unknown_far: null } },
  }
  const control = { ...stats, correct: 0, confirmation_rate: 0 }
  const record = {
    id: 1,
    name: '口罩与侧脸',
    status: 'completed',
    total: 2,
    progress: 2,
    config: {
      methods: ['robust'],
      comparison: {
        arcface: { label: '原图 ArcFace', source: 'https://arxiv.org/abs/1801.07698' },
      },
    },
    comparison: { arcface: { overall: control, scenes: { mask: { ...control, images: 1 } } } },
    summary: { robust: { ...result, vs_baseline: { arcface: delta } } },
  }
  await page.route(
    (url) => url.pathname.startsWith('/api/'),
    (route) => {
      const path = new URL(route.request().url()).pathname
      const data =
        path === '/api/experiment' ? [record] : path === '/api/experiment/1' ? record : []
      return route.fulfill({ json: { data } })
    },
  )
  await page.goto('/experiments?run=1')
  const panel = page.getByRole('region', { name: '公开方法对照' })
  await expect(panel).toContainText('+50.0 个百分点')
  await expect(panel).toContainText('未知误接受率 未评估')
  await page.locator('.scene-filter .el-select__wrapper').click()
  await page.getByRole('option', { name: '戴口罩' }).click()
  await expect(panel).toContainText('+100.0 个百分点')
  await expect(panel.getByRole('link')).toHaveAttribute('href', 'https://arxiv.org/abs/1801.07698')
})

test('超过一页的错图按原编号并排对比，支持筛选、场景联动及原图预览', async ({ page }) => {
  test.setTimeout(45000)
  const scoring = (correct: number, known: number) => ({
    images: known,
    known,
    correct,
    unknown: 0,
    false_accept: 0,
    confirmation_rate: correct / known,
    unknown_far: null,
    mean_ms: 5,
  })
  const metric = (n: number) => ({ overall: scoring(n, 52), scenes: { mask: scoring(0, 1) } })
  const record = {
    id: 2,
    status: 'completed',
    total: 52,
    progress: 52,
    name: '交叉测试',
    config: {
      kind: 'image_batch',
      methods: ['robust'],
      thresholds: { robust: 0.45 },
      comparison: {
        arcface: {
          label: '原图 ArcFace',
          threshold: 0.45,
          source: 'https://arxiv.org/abs/1801.07698',
        },
      },
    },
    summary: { robust: metric(50) },
    comparison: { arcface: metric(39) },
    image_comparison: Array.from({ length: 52 }, (_, i) => ({
      item_index: i,
      filename: 'query/p' + i + '.jpg',
      expected_name: '实际人员',
      scene: i === 51 ? 'mask' : 'backlight',
      methods: {
        robust: {
          result_id: 100 + i,
          outcome: i === 51 ? 'no_face' : i === 17 ? 'wrong_identity' : 'correct',
          predicted_name: i === 17 ? '其他人员' : '实际人员',
          initial_similarity: i === 39 ? 0.31 : undefined,
          similarity: 0.7,
        },
        arcface: {
          outcome: i >= 39 ? 'rejected' : 'correct',
          predicted_name: i >= 39 ? null : '实际人员',
          similarity: i >= 39 ? 0.38 : 0.7,
        },
      },
    })),
  }
  await page.route(
    (url) => url.pathname.startsWith('/api/'),
    (route) => {
      const path = new URL(route.request().url()).pathname
      const data =
        path === '/api/experiment' ? [record] : path === '/api/experiment/2' ? record : []
      return route.fulfill({ json: { data } })
    },
  )
  await page.goto('/experiments?run=2')
  const report = page.getByRole('region', { name: '公开方法对照' })
  await expect(report).toContainText('纠正 12 张', { timeout: 10000 })
  await expect(report).toContainText('新增错误 1 张，共同出错 1 张')
  await expect(report).toContainText('错图对照 · 14 张')
  await expect(report).toContainText('其他人员 · 0.7000')
  await expect(report).toContainText(/逆光复核 · 初次 0\.3100\s*→ 复核 0\.7000/)
  await report.getByRole('button', { name: '原图 ArcFace 拒识 13 张' }).click()
  await expect(report).toContainText('错图对照 · 13 张')
  await expect(report).toContainText('相似度 0.3800 低于阈值 0.4500')
  await report.locator('.btn-next').click()
  await expect(report).toContainText('p51.jpg')
  await report.getByRole('button', { name: /多视图.*漏检 1 张/ }).click()
  await expect(report).toContainText('错图对照 · 1 张')
  await expect(report).toContainText('未检测到人脸')
  const preview = page.waitForRequest((req) => req.url().endsWith('/api/experiment/2/preview/151'))
  await report.getByRole('button', { name: /p51.jpg/ }).click()
  await preview
  const dialog = page.getByRole('dialog', { name: '测试图片' })
  await expect(dialog).toBeVisible()
  await dialog.locator('.el-dialog__headerbtn').click()
  await expect(dialog).toBeHidden()
  await page.locator('.scene-filter .el-select__wrapper').click()
  await page.getByRole('option', { name: '戴口罩' }).click()
  await expect(report).toContainText('错图对照 · 1 张')
  await expect(report).not.toContainText('p17.jpg')
  await expect(report.getByRole('button', { name: '查看全部错图' })).toHaveCount(0)
  await page.setViewportSize({ width: 390, height: 844 })
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1))
    .toBe(true)
})
