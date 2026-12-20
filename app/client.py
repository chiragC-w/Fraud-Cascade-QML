"""Server-side API client. Credentials never enter widgets or messages."""
import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from src.local_config import load_env
from src.service_errors import api_message

load_env()


class APIError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Client:
    def __init__(self):
        try:
            keys = json.loads(os.environ.get('FRAUD_CASCADE_QML_API_KEYS', '{}'))
            principal = os.environ.get('FRAUD_CASCADE_QML_UI_PRINCIPAL')
            if not isinstance(keys, dict) or not keys or (not principal and len(keys) != 1):
                raise ValueError()
            principal = principal or next(iter(keys))
            key = keys[principal]
            if not isinstance(key, str) or len(key) < 32:
                raise ValueError()
            self._key = key
        except (ValueError, KeyError, TypeError):
            raise APIError('Set FRAUD_CASCADE_QML_API_KEYS to a JSON map of principals to keys of at least 32 characters. Select a matching FRAUD_CASCADE_QML_UI_PRINCIPAL.') from None
        try:
            self.base = os.environ.get('FRAUD_CASCADE_QML_API_URL', 'http://127.0.0.1:8000').rstrip('/')
            url = urlsplit(self.base)
            if url.port == 0 or url.username or url.password or url.query or url.fragment or url.path or not url.hostname:
                raise ValueError()
            if url.scheme != 'https' and not (url.scheme == 'http' and url.hostname in {'localhost', '127.0.0.1', '::1'}):
                raise ValueError()
            self.principal = principal
        except (ValueError, KeyError, TypeError):
            raise APIError('Set FRAUD_CASCADE_QML_API_URL to a local HTTP or trusted HTTPS origin without credentials, path or query.') from None

    def request(self, path, body=None, *, raw=None, params=None, idempotency_key=None):
        if params:
            path += '?' + urlencode(params)
        data = raw if raw is not None else json.dumps(body).encode() if body is not None else None
        headers = {'X-API-Key': self._key, 'Content-Type': 'text/csv' if raw is not None else 'application/json'}
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        request = Request(self.base + path, data=data, headers=headers)
        try:
            with build_opener(NoRedirect()).open(request, timeout=120) as response:
                return json.load(response)
        except HTTPError as exc:
            try:
                body = json.loads(exc.read(65536))
            except (OSError, ValueError, RecursionError):
                body = None
            raise APIError(api_message(exc.code, body, legacy=True)) from None
        except TimeoutError:
            raise APIError('Request timed out. Check the job status before resubmitting.') from None
        except (URLError, OSError):
            raise APIError('Cannot reach the backend. Start the legacy service and check FRAUD_CASCADE_QML_API_URL.') from None
        except (ValueError, RecursionError):
            raise APIError('Check FRAUD_CASCADE_QML_API_URL and the API key format. The client expected a JSON response.') from None


def comparison_rows(result):
    rows = []
    for name, metrics in result.get('model_metrics', {}).items():
        interval = metrics.get('average_precision_ci95', [None, None])
        confusion = metrics.get('confusion_matrix')
        rows.append({'Model': name, 'PR-AUC (AP)': metrics.get('average_precision'),
                     '95% lower': interval[0], '95% upper': interval[1],
                     'Recall': metrics.get('recall'), 'False alarms': confusion[0][1] if confusion else None,
                     'Cost': metrics.get('expected_cost'), 'Accuracy': metrics.get('accuracy'),
                     'Always-legitimate accuracy': metrics.get('do_nothing_accuracy')})
    return rows


def quantum_finding(splits):
    comparisons = []
    for record in splits.values():
        metrics = record['result'].get('model_metrics', {})
        if not all(name in metrics for name in ('cascade_quantum', 'classical_only', 'cascade_rbf')):
            continue
        q, c, r = [metrics[name].get('average_precision') for name in ('cascade_quantum', 'classical_only', 'cascade_rbf')]
        if all(value is not None for value in (q, c, r)):
            comparisons.append(q <= c and q <= r)
    if comparisons and len(comparisons) == len(splits) and all(comparisons):
        return 'Saved benchmark finding: the quantum cascade did not beat the classical-only or RBF cascade baselines on PR-AUC in any available split. This does not mean every paired difference is statistically significant.'
    return 'Saved evidence is incomplete or mixed; inspect the model table and paired intervals before drawing a conclusion.'
