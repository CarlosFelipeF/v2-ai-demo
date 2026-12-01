"""httpx auth that signs requests with AWS SigV4 (service lambda), for calling the AI gateway's
IAM-authenticated Lambda Function URL. Credentials come from the Lambda execution role."""

from __future__ import annotations

import boto3
import httpx2 as httpx
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest


class LambdaUrlSigV4(httpx.Auth):
    requires_request_body = True

    def __init__(self, region: str):
        self._region = region
        self._session = boto3.Session()

    def auth_flow(self, request: httpx.Request):
        creds = self._session.get_credentials().get_frozen_credentials()
        aws = AWSRequest(method=request.method, url=str(request.url), data=request.content,
                         headers={"content-type": request.headers.get("content-type", "application/json"),
                                  "host": request.url.host})
        SigV4Auth(creds, "lambda", self._region).add_auth(aws)
        for k, v in aws.headers.items():
            request.headers[k] = v
        yield request
