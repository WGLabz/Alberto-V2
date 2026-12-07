import { test, expect } from '../../../ui/node_modules/@playwright/test';

test('login page renders single-owner form with theme toggle and zero signup', async ({ page }) => {
  await page.goto('/login');
  await expect(page.getByRole('heading', { name: 'Alberto v2' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Sign In' })).toBeVisible();
  await expect(page.getByText(/sign up|register|create account/i)).toHaveCount(0);

  // Verify [data-theme] toggles dark -> light
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await page.getByRole('button', { name: 'Toggle theme' }).click();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
});
