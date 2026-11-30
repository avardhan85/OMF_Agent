
import argparse
import base64
import csv
import json
import os
import sys
import time

from pathlib import Path
from urllib.parse import urlencode
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


# ============================================================
# SAP OMF CONFIGURATION
# ============================================================

DEFAULT_ENDPOINT = (
    "https://api.eu20.oms.cloud.sap/"
    "salesordermanagement/v3/orders"
)

# SAP OMF UAA URL (base URL only; no /oauth/token)
DEFAULT_AUTH_URL = (
    "https://rte-eu20-app-28902-sap-order-management-foundation-omf."
    "authentication.eu20.hana.ondemand.com"
)

DEFAULT_TIMEOUT = 60
DEFAULT_DELAY = 0.5


# ============================================================
# READ OAUTH CONFIGURATION FROM ENVIRONMENT VARIABLES
# ============================================================

def get_oauth_config():

    client_id = os.environ.get("OMF_CLIENT_ID", "")
    client_secret = os.environ.get("OMF_CLIENT_SECRET", "")

    auth_url = os.environ.get(
        "OMF_AUTH_URL",
        DEFAULT_AUTH_URL
    )

    # Remove accidental surrounding whitespace and quotes.
    client_id = client_id.strip().strip('"').strip("'")
    client_secret = client_secret.strip().strip('"').strip("'")
    auth_url = auth_url.strip().strip('"').strip("'").rstrip("/")

    # Validate configuration.
    if not client_id:
        raise ValueError(
            "OMF_CLIENT_ID environment variable is missing."
        )

    if not client_secret:
        raise ValueError(
            "OMF_CLIENT_SECRET environment variable is missing."
        )

    if not auth_url.startswith("https://"):
        raise ValueError(
            "Invalid OMF_AUTH_URL. HTTPS URL is required."
        )

    if auth_url.endswith("/oauth/token"):
        raise ValueError(
            "OMF_AUTH_URL must be the base UAA URL. "
            "Do not include /oauth/token."
        )

    print("\n==========================================")
    print("SAP OMF OAUTH CONFIGURATION")
    print("==========================================")

    print("Client ID loaded:", bool(client_id))
    print("Client ID length:", len(client_id))
    print("Client Secret loaded:", bool(client_secret))
    print("Client Secret length:", len(client_secret))
    print("Authentication URL:", auth_url)

    print("==========================================")

    return client_id, client_secret, auth_url


# ============================================================
# LOAD ORDER PAYLOADS
# ============================================================

def load_payloads(path):

    if not path.exists():
        raise FileNotFoundError(
            f"Payload file not found: {path}"
        )

    with path.open("r", encoding="utf-8-sig") as payload_file:
        payloads = json.load(payload_file)

    if not isinstance(payloads, list) or not payloads:
        raise ValueError(
            "Input file must contain a non-empty JSON array."
        )

    if any(not isinstance(payload, dict) for payload in payloads):
        raise ValueError(
            "Every payload must be a JSON object."
        )

    return payloads


# ============================================================
# GENERATE SAP OMF OAUTH ACCESS TOKEN
# ============================================================

def get_access_token(client_id, client_secret, token_url):

    print("\n==========================================")
    print("SAP OMF OAUTH AUTHENTICATION")
    print("==========================================")

    print("Token URL:", token_url)
    print("Authentication Method: HTTP Basic Authentication")
    print("Grant Type: Client Credentials")

    # --------------------------------------------------------
    # BASIC AUTHENTICATION
    # --------------------------------------------------------

    raw_credentials = f"{client_id}:{client_secret}"

    credentials = base64.b64encode(
        raw_credentials.encode("utf-8")
    ).decode("ascii")

    # --------------------------------------------------------
    # OAUTH REQUEST BODY
    # --------------------------------------------------------

    body = urlencode({
        "grant_type": "client_credentials"
    }).encode("ascii")

    request = Request(
        token_url,
        data=body,
        headers={
            "Accept": "application/json",
            "Authorization": "Basic " + credentials,
            "Content-Type": "application/x-www-form-urlencoded"
        },
        method="POST"
    )

    # --------------------------------------------------------
    # EXECUTE OAUTH REQUEST
    # --------------------------------------------------------

    try:

        with urlopen(request, timeout=30) as response:

            response_body = response.read().decode(
                "utf-8",
                errors="replace"
            )

            print("OAuth HTTP Status:", response.status)

            token_response = json.loads(response_body)

    except HTTPError as error:

        response_body = error.read().decode(
            "utf-8",
            errors="replace"
        )

        print("\nOAUTH AUTHENTICATION FAILED")
        print("HTTP Status:", error.code)
        print("OAuth Response:", response_body)

        if error.code == 401:
            print(
                "\nPlease verify that the client ID and secret "
                "match the successful Postman configuration."
            )

            print(
                "Also verify the UAA URL against the SAP OMF "
                "service key."
            )

        raise RuntimeError(
            f"SAP OAuth failed with HTTP {error.code}: "
            f"{response_body}"
        ) from error

    except URLError as error:

        print("\nOAuth connection error:", error.reason)
        raise

    except json.JSONDecodeError as error:

        raise RuntimeError(
            "OAuth server returned an invalid JSON response."
        ) from error

    # --------------------------------------------------------
    # VALIDATE TOKEN RESPONSE
    # --------------------------------------------------------

    if not isinstance(token_response, dict):
        raise RuntimeError(
            "Invalid OAuth token response format."
        )

    access_token = token_response.get("access_token")

    if not access_token:
        raise RuntimeError(
            "OAuth response does not contain access_token."
        )

    print("\nOAuth token generated successfully.")

    print(
        "Token Type:",
        token_response.get("token_type", "Unknown")
    )

    print(
        "Token Expiry:",
        token_response.get("expires_in", "Unknown"),
        "seconds"
    )

    print("==========================================\n")

    return access_token


# ============================================================
# BUILD HTTP HEADERS
# ============================================================

def build_headers(custom_headers=None):

    if custom_headers is None:
        custom_headers = []

    # --------------------------------------------------------
    # READ ENVIRONMENT VARIABLES
    # --------------------------------------------------------

    client_id, client_secret, auth_url = get_oauth_config()

    # --------------------------------------------------------
    # CONSTRUCT TOKEN URL
    # --------------------------------------------------------

    token_url = auth_url + "/oauth/token"

    # --------------------------------------------------------
    # GENERATE ACCESS TOKEN
    # --------------------------------------------------------

    access_token = get_access_token(
        client_id,
        client_secret,
        token_url
    )

    # --------------------------------------------------------
    # BUILD API REQUEST HEADERS
    # --------------------------------------------------------

    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "Authorization": "Bearer " + access_token
    }

    # --------------------------------------------------------
    # ADDITIONAL CUSTOM HEADERS
    # --------------------------------------------------------

    for header in custom_headers:

        name, separator, value = header.partition(":")

        if not separator or not name.strip() or not value.strip():
            raise ValueError(
                "Custom headers must use Name: value format."
            )

        name = name.strip()

        if name.lower() == "authorization":
            raise ValueError(
                "Authorization header is already configured."
            )

        headers[name] = value.strip()

    print("SAP OMF API authentication configured successfully.")

    return headers


# ============================================================
# SUBMIT SINGLE ORDER PAYLOAD TO SAP OMF
# ============================================================

def post_payload(endpoint, payload, headers, timeout):

    body = json.dumps(
        payload,
        ensure_ascii=False
    ).encode("utf-8")

    request = Request(
        endpoint,
        data=body,
        headers=headers,
        method="POST"
    )

    try:

        with urlopen(request, timeout=timeout) as response:

            response_body = response.read().decode(
                "utf-8",
                errors="replace"
            ).strip()

            return response.status, response_body

    except HTTPError as error:

        response_body = error.read().decode(
            "utf-8",
            errors="replace"
        ).strip()

        return error.code, response_body


# ============================================================
# SAVE EXECUTION RESULTS TO CSV
# ============================================================

def save_results(results, output_file):

    fieldnames = [
        "Payload_Number",
        "Business_Object_ID",
        "Status",
        "HTTP_Status",
        "Processing_Time",
        "Response"
    ]

    with output_file.open(
        "w",
        newline="",
        encoding="utf-8-sig"
    ) as file:

        writer = csv.DictWriter(
            file,
            fieldnames=fieldnames
        )

        writer.writeheader()
        writer.writerows(results)


# ============================================================
# MAIN EXECUTION
# ============================================================

def main():

    parser = argparse.ArgumentParser(
        description=(
            "Sequentially submit JSON order payloads "
            "to SAP OMF."
        )
    )

    parser.add_argument(
        "payload_file",
        type=Path,
        help="JSON file containing order payloads."
    )

    parser.add_argument(
        "--endpoint",
        default=DEFAULT_ENDPOINT,
        help="SAP OMF order API endpoint."
    )

    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT,
        help="HTTP request timeout in seconds."
    )

    parser.add_argument(
        "--delay",
        type=float,
        default=DEFAULT_DELAY,
        help="Delay between payload submissions."
    )

    parser.add_argument(
        "--output",
        type=Path,
        default=Path("omf_execution_results.csv"),
        help="CSV execution results file."
    )

    parser.add_argument(
        "--continue-on-error",
        action="store_true",
        help="Continue processing after an unsuccessful response."
    )

    args = parser.parse_args()

    if args.timeout <= 0 or args.delay < 0:
        parser.error(
            "Timeout must be positive and delay non-negative."
        )

    # --------------------------------------------------------
    # LOAD PAYLOADS AND AUTHENTICATE
    # --------------------------------------------------------

    try:

        payloads = load_payloads(args.payload_file)

        print("\nTotal payloads loaded:", len(payloads))

        # Generate access token once for the execution.
        headers = build_headers()

    except (
        OSError,
        json.JSONDecodeError,
        ValueError,
        RuntimeError,
        URLError,
        TimeoutError
    ) as error:

        print(
            "\nConfiguration / Authentication Error:",
            error,
            file=sys.stderr
        )

        return 2

    # --------------------------------------------------------
    # SEQUENTIAL ORDER PROCESSING
    # --------------------------------------------------------

    results = []

    success_count = 0
    failed_count = 0
    error_count = 0

    print("\n==========================================")
    print("SAP OMF SEQUENTIAL ORDER PROCESSING")
    print("==========================================")

    print("Endpoint:", args.endpoint)
    print("Total Payloads:", len(payloads))
    print("Delay Between Requests:", args.delay, "seconds")

    for index, payload in enumerate(payloads, start=1):

        business_object_id = payload.get(
            "businessObjectId", ""
        )

        print(
            "\nProcessing payload {}/{}".format(
                index,
                len(payloads)
            ),
            flush=True
        )

        print("Business Object ID:", business_object_id)

        start_time = time.time()

        try:

            status, response_body = post_payload(
                args.endpoint,
                payload,
                headers,
                args.timeout
            )

            elapsed_time = round(
                time.time() - start_time,
                2
            )

            if 200 <= status < 300:

                result = "SUCCESS"
                success_count += 1

                print(
                    "SUCCESS | HTTP {} | {} seconds".format(
                        status,
                        elapsed_time
                    )
                )

            else:

                result = "FAILED"
                failed_count += 1

                print(
                    "FAILED | HTTP {} | {}".format(
                        status,
                        response_body[:1000]
                    ),
                    file=sys.stderr
                )

                if status == 401:
                    print(
                        "API returned 401. Check token validity, "
                        "audience, scopes and API authorization."
                    )

            results.append({
                "Payload_Number": index,
                "Business_Object_ID": business_object_id,
                "Status": result,
                "HTTP_Status": status,
                "Processing_Time": elapsed_time,
                "Response": response_body
            })

            # Stop on HTTP failure unless explicitly configured.
            if not 200 <= status < 300:

                if not args.continue_on_error:
                    print(
                        "Stopping execution because of HTTP failure."
                    )
                    break

        except (
            URLError,
            TimeoutError,
            OSError
        ) as error:

            elapsed_time = round(
                time.time() - start_time,
                2
            )

            error_count += 1

            print(
                "ERROR:",
                str(error),
                file=sys.stderr
            )

            results.append({
                "Payload_Number": index,
                "Business_Object_ID": business_object_id,
                "Status": "ERROR",
                "HTTP_Status": "",
                "Processing_Time": elapsed_time,
                "Response": str(error)
            })

            if not args.continue_on_error:
                break

        finally:

            # Save progress after every payload.
            save_results(results, args.output)

        if index < len(payloads):
            time.sleep(args.delay)

    # --------------------------------------------------------
    # EXECUTION SUMMARY
    # --------------------------------------------------------

    print("\n==========================================")
    print("SAP OMF EXECUTION SUMMARY")
    print("==========================================")

    print("Total Payloads:", len(payloads))
    print("Successful:", success_count)
    print("Failed:", failed_count)
    print("Errors:", error_count)
    print("Results File:", args.output.resolve())

    print("==========================================")

    return 1 if failed_count or error_count else 0


# ============================================================
# PROGRAM ENTRY POINT
# ============================================================

if __name__ == "__main__":
    sys.exit(main())
