# Flight Assistant Telegram Bot

A serverless AWS Lambda-based Telegram bot for searching flight tickets using natural language queries.

## Features

- **Natural Language Processing**: Uses LLM to parse user queries like "flights from Krakow to Rome 24-26 June"
- **Aviation Edge Integration**: Searches real flight prices via Aviation Edge API
- **Date Range Support**: Searches multiple dates in a range (fan-out pattern)
- **Pagination**: Navigate results with inline Telegram buttons (Prev/Next)
- **Caching**: DynamoDB-based caching with TTL for results and pagination state
- **Secure**: Webhook secret validation, SSM Parameter Store for secrets

## Architecture

```
Telegram → API Gateway → Lambda Handler
                              │
                              ├─► LLM (parse query)
                              ├─► Aviation Edge API (search flights)
                              ├─► DynamoDB (cache + pagination)
                              └─► Telegram API (send response)
```

## Prerequisites

- AWS CLI configured with appropriate credentials
- AWS SAM CLI installed
- Python 3.12
- Telegram Bot Token (from @BotFather)
- Aviation Edge API Key
- OpenAI API Key (or compatible LLM API)

## Project Structure

```
flight-assistant/
├── template.yaml           # SAM template
├── requirements.txt        # Python dependencies
├── README.md
├── events/
│   ├── message_event.json  # Sample message event
│   └── callback_event.json # Sample callback event
└── src/
    ├── app.py              # Lambda handler
    ├── telegram.py         # Telegram API client
    ├── llm.py              # LLM integration
    ├── aviation_edge.py    # Aviation Edge API client
    ├── storage.py          # DynamoDB operations
    ├── render.py           # Message rendering
    ├── models.py           # Data models
    └── requirements.txt    # Lambda dependencies
```

## Setup

### 1. Create SSM Parameters

Store your secrets in AWS SSM Parameter Store:

```bash
# Telegram Bot Token (from @BotFather)
aws ssm put-parameter \
    --name "/flight-assistant/telegram-token" \
    --value "YOUR_TELEGRAM_BOT_TOKEN" \
    --type SecureString

# LLM API Key (OpenAI or compatible)
aws ssm put-parameter \
    --name "/flight-assistant/llm-api-key" \
    --value "YOUR_OPENAI_API_KEY" \
    --type SecureString

# Aviation Edge API Key
aws ssm put-parameter \
    --name "/flight-assistant/aviationedge-api-key" \
    --value "YOUR_AVIATIONEDGE_API_KEY" \
    --type SecureString

# Webhook Secret (generate a random string)
aws ssm put-parameter \
    --name "/flight-assistant/webhook-secret" \
    --value "$(openssl rand -hex 32)" \
    --type SecureString
```

### 2. Build and Deploy

```bash
# Build the application
sam build

# Deploy (first time - guided)
sam deploy --guided

# Deploy (subsequent times)
sam deploy
```

During guided deployment, you'll be prompted for:
- Stack name: `flight-assistant`
- AWS Region: your preferred region
- Environment: `dev`, `staging`, or `prod`

### 3. Set Up Telegram Webhook

After deployment, get the webhook URL from the outputs and set it up with Telegram:

```bash
# Get webhook secret
WEBHOOK_SECRET=$(aws ssm get-parameter \
    --name "/flight-assistant/webhook-secret" \
    --with-decryption \
    --query 'Parameter.Value' \
    --output text)

# Get your bot token
BOT_TOKEN="YOUR_TELEGRAM_BOT_TOKEN"

# Get webhook URL from SAM deploy output
WEBHOOK_URL="https://your-api-id.execute-api.region.amazonaws.com/dev/webhook"

# Set webhook with secret token
curl -X POST "https://api.telegram.org/bot${BOT_TOKEN}/setWebhook" \
    -H "Content-Type: application/json" \
    -d "{
        \"url\": \"${WEBHOOK_URL}\",
        \"secret_token\": \"${WEBHOOK_SECRET}\"
    }"
```

Verify webhook setup:

```bash
curl "https://api.telegram.org/bot${BOT_TOKEN}/getWebhookInfo"
```

## Local Development

### Prerequisites

```bash
# Install dependencies
pip install -r src/requirements.txt

# Install SAM CLI
pip install aws-sam-cli
```

### Run Locally with SAM

```bash
# Start local API
sam local start-api

# Or invoke function directly with test event
sam local invoke FlightAssistantFunction \
    --event events/message_event.json \
    --env-vars env.json
```

Create `env.json` for local testing:

```json
{
  "FlightAssistantFunction": {
    "SSM_PARAM_TELEGRAM_TOKEN": "/flight-assistant/telegram-token",
    "SSM_PARAM_LLM_API_KEY": "/flight-assistant/llm-api-key",
    "SSM_PARAM_AVIATIONEDGE_API_KEY": "/flight-assistant/aviationedge-api-key",
    "SSM_PARAM_WEBHOOK_SECRET": "/flight-assistant/webhook-secret",
    "CACHE_TABLE_NAME": "FlightSearchCache-dev",
    "PAGINATION_TABLE_NAME": "TelegramPaginationState-dev",
    "LOG_LEVEL": "DEBUG"
  }
}
```

### Test Events

**Message Event** (`events/message_event.json`):
Simulates a user sending a flight search query.

**Callback Event** (`events/callback_event.json`):
Simulates a user clicking a pagination button.

Update the `x-telegram-bot-api-secret-token` header in both files to match your webhook secret.

## Usage

Once deployed, interact with your bot on Telegram:

1. Start the bot: `/start`
2. Search for flights: `"flights from Berlin to Madrid 10-12 April"`
3. Navigate results using Prev/Next buttons

### Example Queries

- `"all flights from Krakow to Rome for 24-26 June"`
- `"flights NYC to London next Friday"`
- `"cheap flights from Warsaw to Paris 15-17 March"`
- `"JFK to LHR business class June 1-3"`

## Configuration

### Environment Variables

| Variable | Description |
|----------|-------------|
| `LOG_LEVEL` | Logging level (DEBUG, INFO, WARNING, ERROR) |
| `SSM_PARAM_TELEGRAM_TOKEN` | SSM parameter name for Telegram token |
| `SSM_PARAM_LLM_API_KEY` | SSM parameter name for LLM API key |
| `SSM_PARAM_AVIATIONEDGE_API_KEY` | SSM parameter name for Aviation Edge key |
| `SSM_PARAM_WEBHOOK_SECRET` | SSM parameter name for webhook secret |
| `CACHE_TABLE_NAME` | DynamoDB table for search cache |
| `PAGINATION_TABLE_NAME` | DynamoDB table for pagination state |

### DynamoDB Tables

**FlightSearchCache**
- `search_id` (PK): Hash of search parameters
- `pages`: JSON array of paginated results
- `total_pages`, `total_results`: Metadata
- `ttl`: Unix timestamp for expiration (30 minutes)

**TelegramPaginationState**
- `session_id` (PK): Hash of `{chat_id}:{message_id}`
- `search_id`: Reference to cached search
- `page`: Current page number
- `ttl`: Unix timestamp for expiration (30 minutes)

## Monitoring

### CloudWatch Logs

```bash
# View recent logs
sam logs -n FlightAssistantFunction --stack-name flight-assistant --tail

# Filter by search_id
sam logs -n FlightAssistantFunction --stack-name flight-assistant \
    --filter "search_id"
```

### Key Metrics to Monitor

- Lambda invocations and errors
- DynamoDB read/write capacity
- API Gateway 4xx/5xx errors

## Troubleshooting

### Common Issues

**"Invalid webhook secret"**
- Ensure the `X-Telegram-Bot-Api-Secret-Token` header matches your SSM parameter

**"I couldn't understand your request"**
- LLM parsing failed; check CloudWatch logs for details
- Ensure your LLM API key is valid

**"Results expired"**
- Cache TTL is 30 minutes; user needs to search again

**"Failed to fetch flight data"**
- Aviation Edge API error; check API key and rate limits

### Debug Mode

Set `LOG_LEVEL=DEBUG` in environment variables for verbose logging.

## Cost Optimization

- DynamoDB uses PAY_PER_REQUEST (no minimum cost)
- Lambda billed per invocation (first 1M free)
- Cache reduces redundant API calls
- SSM Parameter Store: Standard parameters are free

## Security

- All secrets stored in SSM Parameter Store (SecureString)
- Webhook validates secret token
- Lambda has minimal IAM permissions
- API Gateway uses HTTPS only
- DynamoDB TTL auto-deletes expired data

## License

MIT License
