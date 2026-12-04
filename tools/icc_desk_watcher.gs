/**
 * ICC BizNews Desk: official-source watcher and publishing timer (Google Apps Script).
 *
 * Runs free on Google's servers (no GitHub minutes). One trigger every 15 minutes does two jobs:
 *   1. Watcher: checks RBI press releases, RBI notifications, SEBI and PIB (Finance). A Level 1 item (rate
 *      decision, penalty, licence action, new rules for customers ...) starts the robot at once (trigger=watch).
 *      07:00-23:00 every 15 minutes, hourly overnight. The robot emails the desk when the story is live.
 *   2. Timer: makes sure each publishing slot (07:00, 09:00 ... 23:00 IST) gets its run (trigger=timer),
 *      even when GitHub's own schedule is late. The robot itself skips a slot that is already filled.
 * "Cover this" for any other link: GitHub > Actions > ICC BizNews Desk > Run workflow > paste it in topic_url.
 *
 * Setup (once), signed in as the shared desk Google account:
 *   Project Settings > Script properties: GITHUB_TOKEN = fine-grained token with "Actions: read and write"
 *   on ClickkerNews/icc-biznews-desk. Optional DESK_EMAIL (default: this Google account's own inbox).
 * Then run install() once and allow the permissions it asks for.
 */

var REPO = 'ClickkerNews/icc-biznews-desk';
var WORKFLOW = 'desk.yml';
var SLOTS = ['07:00', '09:00', '11:00', '13:00', '15:00', '17:00', '19:00', '21:00', '23:00'];
var URGENT_PER_DAY = 4;

var LEVEL1 = new RegExp([
  'repo rate', 'policy rate', 'resolution of the monetary policy', 'monetary policy statement',
  'cash reserve ratio', '\\bcrr\\b', 'statutory liquidity ratio', 'monetary penalty', 'imposes? (a )?penalty',
  'penalt(y|ies) on', 'cancel(s|led|lation)? .*(licen[cs]e|registration)', 'certificate of registration',
  'section 35a', 'all.inclusive directions', 'amalgamation', 'merger of',
  '(appoint(s|ed|ment)|new) (rbi )?(deputy )?governor', 'deposit insurance', 'moratorium',
  'upi (limit|transaction limit)', 'know your customer.*(directions|amendment)', 'interest rate on (deposits|savings)'
].join('|'), 'i');

var LEVEL3 = /money market operations|auction|treasury bills|t-bills|weekly statistical|reserve money|cut-off|underwriting|state government securities|variable rate (reverse )?repo|vrrr? auction/i;

function install() {
  ScriptApp.getProjectTriggers().forEach(function (t) {
    if (t.getHandlerFunction() === 'tick') ScriptApp.deleteTrigger(t);
  });
  ScriptApp.newTrigger('tick').timeBased().everyMinutes(15).create();
  // first run: remember what is already published so old items do not fire
  seed_();
  Logger.log('Installed. The watcher and timer now run every 15 minutes.');
}

function tick() {
  var now = new Date();
  var ist = Utilities.formatDate(now, 'Asia/Kolkata', 'HH:mm');
  var hour = parseInt(ist.substr(0, 2), 10), minute = parseInt(ist.substr(3, 2), 10);
  try { timer_(ist); } catch (e) { Logger.log('timer: ' + e); }
  var night = hour >= 23 || hour < 7;
  if (!night || minute < 15) {
    try { watch_(); } catch (e) { Logger.log('watch: ' + e); }
  }
}

// ---------- 1. watcher ----------
function sources_() {
  return [
    {name: 'RBI', url: 'https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx', type: 'rbi',
     link: 'BS_PressReleaseDisplay\\.aspx\\?prid=\\d+'},
    {name: 'RBI', url: 'https://www.rbi.org.in/Scripts/NotificationUser.aspx', type: 'rbi',
     link: 'NotificationUser\\.aspx\\?Id=\\d+[^"\'\\s>]*'},
    {name: 'SEBI', url: 'https://www.sebi.gov.in/sebirss.xml', type: 'rss'},
    {name: 'PIB', url: 'https://www.pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=3', type: 'rss'}
  ];
}

function fetchItems_(src) {
  var res = UrlFetchApp.fetch(src.url, {muteHttpExceptions: true, followRedirects: true,
    headers: {'User-Agent': 'Mozilla/5.0 (ICC BizNews Desk watcher)'}});
  if (res.getResponseCode() !== 200) return [];
  var body = res.getContentText();
  var out = [];
  if (src.type === 'rss') {
    var re = /<item>[\s\S]*?<title>([\s\S]*?)<\/title>[\s\S]*?<link>([\s\S]*?)<\/link>/g, m;
    while ((m = re.exec(body)) && out.length < 30) {
      out.push({title: clean_(m[1]), link: clean_(m[2])});
    }
  } else {
    var today = Utilities.formatDate(new Date(), 'Asia/Kolkata', 'MMM dd, yyyy');
    var pat = new RegExp('(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) (\\d{1,2}), (\\d{4})|href=["\']?([^"\'\\s>]*?' +
                         src.link + ')["\']?[^>]*>([\\s\\S]*?)</a>', 'g');
    var cur = null, m2;
    while ((m2 = pat.exec(body)) && out.length < 40) {
      if (m2[1]) { cur = m2[1] + ' ' + m2[2] + ', ' + m2[3]; continue; }
      if (cur !== today) continue;  // only today's items
      var t = clean_(m2[5]);
      if (t.length < 15) continue;
      var l = m2[4].replace(/&amp;/g, '&');
      if (l.indexOf('http') !== 0) l = 'https://www.rbi.org.in/Scripts/' + l.split('/').pop();
      out.push({title: t, link: l});
    }
  }
  return out.map(function (x) { x.source = src.name; return x; });
}

function clean_(s) {
  return String(s).replace(/<!\[CDATA\[|\]\]>/g, '').replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&')
    .replace(/\s+/g, ' ').trim();
}

function seen_() {
  var raw = PropertiesService.getScriptProperties().getProperty('SEEN') || '[]';
  return JSON.parse(raw);
}

function saveSeen_(list) {
  PropertiesService.getScriptProperties().setProperty('SEEN', JSON.stringify(list.slice(-400)));
}

function seed_() {
  var seen = seen_();
  sources_().forEach(function (s) {
    try { fetchItems_(s).forEach(function (it) { if (seen.indexOf(it.link) < 0) seen.push(it.link); }); }
    catch (e) { Logger.log(s.url + ': ' + e); }
  });
  saveSeen_(seen);
}

function watch_() {
  var seen = seen_(), changed = false;
  sources_().forEach(function (s) {
    var items;
    try { items = fetchItems_(s); } catch (e) { Logger.log(s.url + ': ' + e); return; }
    items.forEach(function (it) {
      if (seen.indexOf(it.link) >= 0) return;
      seen.push(it.link); changed = true;
      if (LEVEL3.test(it.title)) return;
      if (LEVEL1.test(it.title)) {
        if (urgentCount_() >= URGENT_PER_DAY) {
          desk_('ICC Desk: Level 1 item, urgent limit reached',
                'Level 1 item from ' + s.name + '. Today\'s urgent limit is reached, so the next scheduled run ' +
                'will consider it.\n\n' + it.title + '\n' + it.link);
          return;
        }
        var ok = dispatch_({mode: 'publish', stories: '1', trigger: 'watch', topic_url: it.link,
                            topic_title: it.title.substr(0, 250)});
        if (ok) bumpUrgent_();
        else desk_('ICC Desk: could not start the robot',
                   'Level 1 item from ' + s.name + ', but GitHub refused the start (check GITHUB_TOKEN). ' +
                   'Please cover it by hand or with Run workflow.\n\n' + it.title + '\n' + it.link);
      }
    });
  });
  if (changed) saveSeen_(seen);
}

function urgentCount_() {
  var p = PropertiesService.getScriptProperties();
  var day = Utilities.formatDate(new Date(), 'Asia/Kolkata', 'yyyy-MM-dd');
  return p.getProperty('URGENT_DAY') === day ? parseInt(p.getProperty('URGENT_N') || '0', 10) : 0;
}

function bumpUrgent_() {
  var p = PropertiesService.getScriptProperties();
  var day = Utilities.formatDate(new Date(), 'Asia/Kolkata', 'yyyy-MM-dd');
  p.setProperties({URGENT_DAY: day, URGENT_N: String(urgentCount_() + 1)});
}

// ---------- 2. timer ----------
function timer_(ist) {
  var p = PropertiesService.getScriptProperties();
  var day = Utilities.formatDate(new Date(), 'Asia/Kolkata', 'yyyy-MM-dd');
  var mins = parseInt(ist.substr(0, 2), 10) * 60 + parseInt(ist.substr(3, 2), 10);
  SLOTS.forEach(function (s) {
    var sm = parseInt(s.substr(0, 2), 10) * 60 + parseInt(s.substr(3, 2), 10);
    var key = 'SLOT_' + day + '_' + s;
    // 10-25 minutes after the slot: a backup start in case GitHub's schedule is late (the robot skips filled slots)
    if (mins >= sm + 10 && mins < sm + 25 && !p.getProperty(key)) {
      p.setProperty(key, '1');
      dispatch_({mode: 'publish', stories: '1', trigger: 'timer', topic_url: '', topic_title: ''});
    }
  });
}

// ---------- helpers ----------
function dispatch_(inputs) {
  var token = PropertiesService.getScriptProperties().getProperty('GITHUB_TOKEN');
  var res = UrlFetchApp.fetch('https://api.github.com/repos/' + REPO + '/actions/workflows/' + WORKFLOW + '/dispatches', {
    method: 'post', muteHttpExceptions: true, contentType: 'application/json',
    headers: {Authorization: 'Bearer ' + token, Accept: 'application/vnd.github+json'},
    payload: JSON.stringify({ref: 'main', inputs: inputs})});
  Logger.log('dispatch ' + JSON.stringify(inputs) + ' -> ' + res.getResponseCode());
  return res.getResponseCode() === 204;
}

function desk_(subject, body) {
  var to = PropertiesService.getScriptProperties().getProperty('DESK_EMAIL') || Session.getEffectiveUser().getEmail();
  if (to) MailApp.sendEmail(to, subject, body);
}

/** Test helpers: run by hand from the editor. */
function testWatcherOnce() { watch_(); }
function testDesk() { desk_('ICC Desk watcher is connected', 'This test email came from the ICC Desk watcher.'); }
