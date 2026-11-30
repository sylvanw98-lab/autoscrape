// 从已登录的创作者后台读取明确标注的账号粉丝总数
async function captureFollowers(page, fs, root, platform) {
  try {
    const home = {
      xhs: "https://creator.xiaohongshu.com/",
      douyin: "https://creator.douyin.com/creator-micro/home",
      channels: "https://channels.weixin.qq.com/platform",
    };
    if (platform === "xhs") {
      await page.cdp("Network.enable");
      await page.events();
    }
    await page.goto(home[platform]);
    if (platform === "xhs") {
      await page.events();
      await page.reload();
    }
    const countOnPage = () => {
      const pattern = /^(?:(?:粉丝总数|粉丝数|总粉丝数|粉丝量|粉丝累计数量|粉丝总量|粉丝)\s*[:：]?\s*([\d,]+)|([\d,]+)\s*(?:粉丝总数|粉丝数|总粉丝数|粉丝量|粉丝累计数量|粉丝总量|粉丝))$/;
      const values = new Set();
      for (const element of document.querySelectorAll("a, div, span, p, dt, dd, strong")) {
        if (!element.getClientRects().length) continue;
        const match = element.innerText?.trim().match(pattern);
        if (match) values.add(Number((match[1] || match[2]).replaceAll(",", "")));
      }
      if (values.size !== 1) return null;
      const [followers] = values;
      return Number.isSafeInteger(followers) ? followers : null;
    };
    let followers;
    let source;
    if (platform === "xhs") {
      await page.waitForFunction(() => document.body.innerText.includes("数据最后更新时间") &&
        [...document.querySelectorAll(".description-text")]
          .some((element) => element.innerText.includes("粉丝数") && element.querySelector(".numerical")),
      undefined, { timeout: 15000 });
      const response = (await page.events()).find((event) => event.method === "Network.responseReceived" &&
        /\/creator\/home\/personal_info(?:\?|$)/.test(event.params?.response?.url || ""));
      if (!response) throw new Error("未取得账号资料响应");
      const body = await page.cdp("Network.getResponseBody", { requestId: response.params.requestId });
      const raw = body.base64Encoded ? Buffer.from(body.body, "base64").toString("utf8") : body.body;
      followers = JSON.parse(raw).data?.fans_count;
      const displayed = await page.evaluate(() => {
        const label = [...document.querySelectorAll(".description-text span")]
          .find((element) => element.textContent.trim() === "粉丝数");
        const value = label?.parentElement.querySelector(".numerical")?.textContent.trim();
        return value && /^[\d,]+$/.test(value) ? Number(value.replaceAll(",", "")) : null;
      });
      if (!Number.isSafeInteger(followers) || followers < 0 || displayed !== followers) {
        throw new Error("接口粉丝总数与页面显示不一致");
      }
      source = "creator/home/personal_info.fans_count";
    } else {
      await page.waitForFunction(() => document.body?.innerText.includes("粉丝"), undefined, { timeout: 5000 });
      followers = await page.evaluate(countOnPage);
    }
    if (followers !== null) {
      const fetchedAt = Date.now();
      const directory = root + "data/raw/" + ACCOUNT_TYPE + "/followers/" + platform;
      await fs.mkdir(directory, { recursive: true });
      await fs.writeFile(directory + "/" + fetchedAt + ".json", JSON.stringify({ fetchedAt, followers, source }));
      console.log(platform + "：已记录粉丝数 " + followers);
    } else {
      console.log(platform + "：页面没有可确认的粉丝总数");
    }
  } catch (error) {
    if (/control|inactive|unassigned|delegated|EGO_SPACE/i.test(error.message)) throw error;
    console.log(platform + "：未读取到账号粉丝总数");
  }
}
