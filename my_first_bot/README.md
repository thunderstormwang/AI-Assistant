# Telegram Claude Bot

傳文字給 bot，它會把訊息交給本機的 Claude CLI，再把 Claude 的回覆傳回 Telegram。同一個對話視窗有記憶，傳 `/new` 可以開始新對話。

## 0. 前置需求

- 已安裝 [uv](https://docs.astral.sh/uv/)。
- 已安裝 Claude Code 並登入，在終端機執行 `claude` 可以正常對話。bot 沿用這份登入，不需要另外設定 API key。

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
Copy-Item my_first_bot/.env.example my_first_bot/.env
```

編輯 `my_first_bot/.env`：

```
TELEGRAM_BOT_TOKEN=1234567890:AAH...
```

`my_first_bot/.env` 已列入 `.gitignore`，不會被 commit。

## 3. 啟動

```powershell
uv run my_first_bot/bot.py
```

第一次執行時 uv 會自動安裝相依套件。看到 `Bot started` 就表示已經在收訊息。按 `Ctrl+C` 停止。

## 4. 設定 chat ID 白名單

bot 是公開的，任何人搜尋到 username 都能傳訊息給它，所以程式只回應白名單內的對話，其餘一律忽略且不回覆。第一次啟動時白名單是空的，bot 不會回覆任何人，這是預期行為。

1. 啟動 bot 後傳一則訊息給它，終端機會印出：

   ```
   WARNING bot: blocked chat_id=123456789
   ```

2. 把這個數字填進 `my_first_bot/.env`：

   ```
   ALLOWED_CHAT_IDS=123456789
   ```

   多個 ID 用逗號分隔，例如 `123456789,987654321`。

3. 按 `Ctrl+C` 停止，再重新啟動。之後傳訊息就會收到回覆。

白名單留空時會擋下所有人，而不是放行所有人。

## 5. 測試

| 你傳的 | bot 的反應 |
|---|---|
| `我叫小明` | Claude 的回覆 |
| `我叫什麼？` | 回答小明，因為同一個對話有記憶 |
| `/new` | `已開始新對話。` |
| `我叫什麼？` | 不知道，因為記憶已清除 |
| `幫我查明天台北的天氣` | 上網搜尋後整理出的預報 |
| `你有哪些 skill？` | 你的全域 skill 清單 |

等待 Claude 回覆時，Telegram 會顯示 bot「輸入中」。一則回覆通常要幾秒到幾十秒。

## 運作方式

每收到一則訊息，bot 會啟動一次 `claude -p`，訊息內容從 stdin 傳入，回覆以 JSON 取回。

### 對話記憶

`claude -p` 每次都是新的行程，本身不記得上一則訊息。Claude CLI 會把對話存在磁碟上並給它一個 `session_id`，下次帶 `--resume <session_id>` 才會接續。

bot 用 `my_first_bot/sessions.json` 記錄每個對話視窗（`chat_id`）對應的 `session_id`：

```json
{ "123456789": "a1b2c3d4-..." }
```

`/new` 會刪掉該視窗的那一筆，下一則訊息就開始新對話。舊對話的紀錄檔仍留在 `~/.claude/projects/` 底下，只是 bot 不再接續它。

### 安全限制

Telegram 訊息會直接變成在這台電腦上執行的 prompt，所以 Claude 只拿得到兩個工具：

| 工具 | 用途 |
|---|---|
| `Skill` | 列出並載入你的全域 skill，用其中的知識回答 |
| `WebSearch` | 上網搜尋，例如查天氣、查資料 |

其餘一律關閉：

- 不能執行指令、不能讀寫檔案、不能開啟指定網址，被要求時會直接說做不到。
- `--strict-mcp-config`：不載入你個人設定中的任何 MCP server。
- Claude 在獨立的 `my_first_bot/workspace/` 資料夾中執行，不會讀到這個 repo 的內容。

skill 只是一份指示文件。需要執行指令或改檔案的 skill（例如 `git-commit`）可以被載入並說明作法，但無法實際執行。

要增減工具，修改 `bot.py` 的 `ALLOWED_TOOLS`，並同步更新 `SYSTEM_PROMPT` 裡對工具的描述。每多開一個工具，Telegram 訊息能在這台電腦上做的事就多一分，請針對具體用途逐一加入。

你個人的全域 `~/.claude/CLAUDE.md` 仍會被載入，所以回覆會遵守其中的指示（例如使用的語言）。

## 選用設定

以下都寫在 `my_first_bot/.env`，留空則使用預設值。

| 變數 | 預設 | 說明 |
|---|---|---|
| `CLAUDE_MODEL` | Claude CLI 的預設模型 | 回覆使用的模型，例如 `sonnet`、`opus` |
| `CLAUDE_TIMEOUT_SECONDS` | `300` | 單則回覆最久等待秒數，逾時會回報失敗 |
| `CLAUDE_WORKDIR` | `my_first_bot/workspace` | Claude 執行的資料夾。對話是依資料夾儲存的，改掉後原有對話無法接續 |

## 注意事項

- 程式停止時 bot 不會回覆。停止期間收到的訊息，Telegram 會保留約 24 小時，下次啟動時補送。
- 終端機出現不認識的 `blocked chat_id`，代表有其他人傳訊息給 bot，已被擋下。
- 群組的 chat ID 是另一個負數，加入白名單後群內所有人都能使用 bot，並共用同一段對話記憶。
- 除了 `/new` 以外的指令（例如 `/start`）會被忽略。
- 回覆以純文字顯示，超過 4096 字會自動拆成多則。
- 每則訊息都會消耗你 Claude 帳號的用量。
