/* Sends the emails of PharmaAssistant from your own Gmail (100 people a day).
   script.google.com > New project > paste this > Deploy > New deployment > Web app
   Execute as: Me. Who has access: Anyone. Then copy the address that ends with /exec.
   Whoever has that address can send email as you, so keep it as secret as a password. */
function doPost(e) {
  var answer;
  try {
    var m = JSON.parse(e.postData.contents);
    MailApp.sendEmail({ to: m.to, subject: m.subject, body: m.text, htmlBody: m.html || undefined, name: 'PharmaAssistant' });
    answer = { ok: true };
  } catch (error) {
    answer = { ok: false, error: String(error) };
  }
  return ContentService.createTextOutput(JSON.stringify(answer)).setMimeType(ContentService.MimeType.JSON);
}
