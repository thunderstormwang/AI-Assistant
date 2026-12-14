# Telegram Echo Bot

傳文字給 bot，它會回覆 `Hello World {你說的內容}`。目前不呼叫 AI，只在本機執行。

## 1. 申請 bot token

1. 在 Telegram 搜尋 **@BotFather**（名稱旁有藍色勾勾的官方帳號），點進去按 **Start**。
2. 傳送 `/newbot`。
3. 依提示輸入 bot 的顯示名稱，例如 `My Assistant`。
4. 再輸入 bot 的 username，必須以 `bot` 結尾且全 Telegram 唯一，例如 `roody_assistant_bot`。
5. BotFather 會回一串 token，格式類似 `1234567890:AAH...`。

token 等同這個 bot 的密碼，不要貼到任何公開的地方。外洩時對 BotFather 傳 `/revoke` 可以換新的。

## 2. 設定 token

複製範本並填入 token：

```powershell
Copy-Item Bot/.env.example Bot/.env
```

編輯 `Bot/.env`：

```
TELEGRAM_BOT_TOKEN=1234567890:AAH...
```

`Bot/.env` 已列入 `.gitignore`，不會被 commit。

## 3. 啟動

```powershell
uv run Bot/bot.py
```

第一次執行時 uv 會自動安裝相依套件。看到 `Bot started` 就表示已經在收訊息。按 `Ctrl+C` 停止。

## 4. 測試

在 Telegram 搜尋剛才設定的 bot username，按 **Start**，然後傳任何文字。

| 你傳的 | bot 回的 |
|---|---|
| `你好` | `Hello World 你好` |
| `/start` | `Hello World /start` |

第一次測試時白名單還是空的，bot 不會回覆，這是預期行為。請接著做下一步。

## 5. 設定 chat ID 白名單

bot 是公開的，任何人搜尋到 username 都能傳訊息給它，所以程式只回應白名單內的對話，其餘一律忽略且不回覆。

1. 啟動 bot 後傳一則訊息給它，終端機會印出：

   ```
   WARNING bot: blocked chat_id=123456789
   ```

2. 把這個數字填進 `Bot/.env`：

   ```
   ALLOWED_CHAT_IDS=123456789
   ```

   多個 ID 用逗號分隔，例如 `123456789,987654321`。

3. 按 `Ctrl+C` 停止，再重新啟動。之後傳訊息就會收到回覆。

白名單留空時會擋下所有人，而不是放行所有人。

## 注意事項

- 程式停止時 bot 不會回覆。停止期間收到的訊息，Telegram 會保留約 24 小時，下次啟動時補送。
- 終端機出現不認識的 `blocked chat_id`，代表有其他人傳訊息給 bot，已被擋下。
- 群組的 chat ID 是另一個負數，加入白名單後群內所有人都能使用 bot。
