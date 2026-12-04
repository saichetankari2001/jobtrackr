// CloudFront Function (viewer request, default behaviour only, so /api/* never reaches it).
// React Router handles paths like /insights in the browser, so any path whose last segment
// has no file extension is served index.html. Real files (/assets/*.js, /favicon.svg) pass through.
// oxlint-disable-next-line no-unused-vars
function handler(event) {
  var request = event.request
  var lastSegment = request.uri.split('/').pop()
  if (lastSegment.indexOf('.') === -1) {
    request.uri = '/index.html'
  }
  return request
}
