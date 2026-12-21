/**
 * CloudFront Function (cloudfront-js-2.0): www.echo9.net -> https://echo9.net 301 (JIN-400).
 * Viewer-request on the 9host-landing distribution's default behaviour only (not on preview).
 *
 *   Host www.echo9.net (any case) -> 301, location 'https://echo9.net' + uri + query,
 *                                    cache-control max-age=3600.
 *   Any other Host, or none       -> the request, untouched. No URI edits on the apex path.
 *
 * FAIL OPEN: the redirect is built inside try/catch; on any exception (a malformed event) the
 * request is served unchanged, so a bad input can never turn into an apex/www error.
 * The redirect origin is a constant, never taken from the Host header. The query string is
 * rebuilt from multiValue when present (never value + multiValue), else value, with values kept
 * as received (still percent-encoded); repeated keys come out grouped (y=1&z=2&y=3 ->
 * y=1&y=3&z=2) and an empty value is written as the bare key (a and b= both -> a, b).
 * A Location with any character outside printable ASCII drops the query string; if the path
 * itself is not printable ASCII the request is served unchanged.
 * Pinned by infra/tests/edge-functions.test.mjs; CI runs it in the real runtime first
 * (infra/tests/cf_test_function.py --suite www-redirect). No imports, no KVS, no async/await.
 */
var WWW_HOST = 'www.echo9.net';
var APEX_ORIGIN = 'https://echo9.net';
var PRINTABLE = /^[\x21-\x7e]+$/;

function queryString(qs) {
  if (qs === null || typeof qs !== 'object') throw new Error('querystring');
  var parts = [];
  for (var key in qs) {
    var entry = qs[key];
    if (entry === null || typeof entry !== 'object') throw new Error('querystring entry');
    var values = [];
    if (entry.multiValue) {
      if (!Array.isArray(entry.multiValue)) throw new Error('multiValue');
      for (var i = 0; i < entry.multiValue.length; i++) {
        var item = entry.multiValue[i];
        if (item === null || typeof item !== 'object' || typeof item.value !== 'string') throw new Error('multiValue');
        values.push(item.value);
      }
    } else {
      if (typeof entry.value !== 'string') throw new Error('value');
      values.push(entry.value);
    }
    for (var j = 0; j < values.length; j++) {
      parts.push(values[j] === '' ? key : key + '=' + values[j]);
    }
  }
  return parts.join('&');
}

function redirectWww(request) {
  var uri = request.uri;
  if (typeof uri !== 'string' || uri.charAt(0) !== '/') throw new Error('uri');
  var location = APEX_ORIGIN + uri;
  if (!PRINTABLE.test(location)) throw new Error('uri not printable');
  var qs = queryString(request.querystring);
  if (qs !== '' && PRINTABLE.test(location + '?' + qs)) location = location + '?' + qs;
  return {
    statusCode: 301,
    statusDescription: 'Moved Permanently',
    headers: {
      'location': { value: location },
      'cache-control': { value: 'max-age=3600' }
    }
  };
}

function handler(event) {
  var request = event && event.request;
  var host = request && request.headers && request.headers.host && request.headers.host.value;
  if (typeof host !== 'string' || host.toLowerCase() !== WWW_HOST) return request;
  try {
    return redirectWww(request);
  } catch (e) {
    return request;
  }
}
