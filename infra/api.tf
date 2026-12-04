# POST /api/follow-up: API Gateway HTTP API (throttled) → Lambda running FastAPI via Mangum.

data "aws_iam_policy_document" "lambda_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "lambda" {
  name               = "jobtrackr-api-lambda"
  assume_role_policy = data.aws_iam_policy_document.lambda_trust.json
}

resource "aws_cloudwatch_log_group" "lambda" {
  name              = "/aws/lambda/jobtrackr-api"
  retention_in_days = 14
}

# Least privilege: write its own logs and read the one key parameter. Nothing else.
data "aws_iam_policy_document" "lambda" {
  statement {
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.lambda.arn}:*"]
  }
  statement {
    actions   = ["ssm:GetParameter"]
    resources = ["arn:aws:ssm:${local.region}:${local.account_id}:parameter${local.matilda_key_param}"]
  }
}

resource "aws_iam_role_policy" "lambda" {
  name   = "jobtrackr-api-lambda"
  role   = aws_iam_role.lambda.id
  policy = data.aws_iam_policy_document.lambda.json
}

resource "aws_lambda_function" "api" {
  function_name    = "jobtrackr-api"
  role             = aws_iam_role.lambda.arn
  runtime          = "python3.13"
  architectures    = ["arm64"]
  handler          = "app.lambda_handler.handler"
  filename         = var.lambda_zip_path
  source_code_hash = filebase64sha256(var.lambda_zip_path)
  memory_size      = 256
  timeout          = 30

  reserved_concurrent_executions = var.lambda_reserved_concurrency

  environment {
    variables = {
      MATILDA_API_KEY_PARAM = local.matilda_key_param
      APP_TIMEZONE          = var.app_timezone
    }
  }

  depends_on = [aws_cloudwatch_log_group.lambda, aws_iam_role_policy.lambda]
}

resource "aws_apigatewayv2_api" "api" {
  name          = "jobtrackr-api"
  protocol_type = "HTTP"
}

resource "aws_apigatewayv2_integration" "lambda" {
  api_id                 = aws_apigatewayv2_api.api.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.api.invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "follow_up" {
  api_id    = aws_apigatewayv2_api.api.id
  route_key = "POST /api/follow-up"
  target    = "integrations/${aws_apigatewayv2_integration.lambda.id}"
}

# Everything else also reaches FastAPI, so it returns our JSON 404 instead of API Gateway's.
resource "aws_apigatewayv2_route" "default" {
  api_id    = aws_apigatewayv2_api.api.id
  route_key = "$default"
  target    = "integrations/${aws_apigatewayv2_integration.lambda.id}"
}

resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.api.id
  name        = "$default"
  auto_deploy = true

  # Cost guard: at most 1 request/second on average, bursts of 5. Extra requests get 429.
  default_route_settings {
    throttling_rate_limit  = 1
    throttling_burst_limit = 5
  }
}

resource "aws_lambda_permission" "api_gateway" {
  statement_id  = "AllowApiGatewayInvoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.api.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.api.execution_arn}/*/*"
}
