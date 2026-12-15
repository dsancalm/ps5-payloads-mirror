// Cloudflare Worker cron trigger for the hourly mirror workflow.
// The token is configured as a Worker secret; never put it in this file.
const DISPATCH_URL =
  "https://api.github.com/repos/dsancalm/ps5-payloads-mirror/actions/workflows/hourly.yml/dispatches";

export default {
  async scheduled(_controller, env) {
    if (!env.GITHUB_TOKEN) {
      throw new Error("Missing GITHUB_TOKEN Worker secret");
    }

    const response = await fetch(DISPATCH_URL, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${env.GITHUB_TOKEN}`,
        Accept: "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "ps5-mirror-cron",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ ref: "main" }),
    });

    if (!response.ok) {
      const detail = (await response.text()).slice(0, 500);
      throw new Error(`GitHub workflow_dispatch failed (${response.status}): ${detail}`);
    }
  },
};
