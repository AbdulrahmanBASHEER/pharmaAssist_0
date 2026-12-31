/* Sends the emails of PharmaAssistant from your own Gmail (100 people a day).
   It sends only what the server below has waiting under the name it is called with, so its address is no secret.
   script.google.com > New project > paste this > Deploy > New deployment > Web app
   Execute as: Me. Who has access: Anyone. The address that ends with /exec goes into MAIL_HOOK_URL in render.yaml. */
var SERVER = 'https://pharmaassistant-ps.onrender.com';

function doPost(e) {
  var answer;
  try {
    var name = String(JSON.parse(e.postData.contents).name);
    if (!/^[\w-]{43}$/.test(name)) throw new Error('no such email');
    var m = JSON.parse(UrlFetchApp.fetch(SERVER + '/api/outbox/' + name).getContentText());
    MailApp.sendEmail({ to: m.to, subject: m.subject, body: m.text, htmlBody: m.html || undefined, name: 'PharmaAssistant' });
    answer = { ok: true };
  } catch (error) {
    answer = { ok: false, error: String(error) };
  }
  return ContentService.createTextOutput(JSON.stringify(answer)).setMimeType(ContentService.MimeType.JSON);
}
