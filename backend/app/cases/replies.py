"""What we tell a caller, in the language they wrote in.

These texts are fixed, so that no reply can leak another person's name, balance or account (CN-02).
"""

from typing import Literal

Language = Literal["BANGLA", "BANGLISH", "ENGLISH"]
Texts = dict[Language, str]

RECOVERED: Texts = {
    "BANGLA": "আপনার চুরি হওয়া {saved} টাকার পুরোটাই ফ্রিজ করা হয়েছে। টাকা ফেরত দেওয়ার কাজ এখন ব্যাংক করবে, তারাই আপনার সঙ্গে যোগাযোগ করবে। PIN বা কোড কাউকে দেবেন না।",
    "BANGLISH": "Apnar churi howa {saved} takar purotai freeze kora hoyeche. Taka ferot dewar kaj ekhon bank korbe, tarai apnar sathe jogajog korbe. PIN ba code kauke diben na.",
    "ENGLISH": "We froze all {saved} Tk that was taken from you. Your bank now handles the return and will contact you. Never share your PIN or a code.",
}
PARTIAL: Texts = {
    "BANGLA": "চুরি হওয়া {total} টাকার মধ্যে {saved} টাকা ফ্রিজ করা গেছে। বাকি টাকা আমরা ধরার আগেই তুলে নেওয়া হয়েছে। ফ্রিজ করা টাকা ফেরতের ব্যাপারে ব্যাংক আপনার সঙ্গে যোগাযোগ করবে। থানায় জিডি করে রাখুন।",
    "BANGLISH": "Churi howa {total} takar moddhe {saved} taka freeze kora geche. Baki taka amra dhorar agei tule newa hoyeche. Freeze kora takar bepare bank apnar sathe jogajog korbe. Thanay GD kore rakhun.",
    "ENGLISH": "We froze {saved} Tk of the {total} Tk that was taken. The rest was gone before we could stop it. Your bank will contact you about the frozen money. Please file a police report (GD) if you haven't.",
}
LOST: Texts = {
    "BANGLA": "দুঃখিত, চুরি হওয়া {total} টাকা আটকানো যায়নি। আমরা ধরার আগেই টাকা সরিয়ে ফেলা হয়েছে। থানায় জিডি করুন এবং কপি ব্যাংকে দিন। সব তথ্য ব্যাংককে জানানো হয়েছে।",
    "BANGLISH": "Dukkhito, churi howa {total} taka atkano jayni. Amra dhorar agei taka shoriye fela hoyeche. Thanay GD korun ebong copy bank e din. Shob tottho bank ke janano hoyeche.",
    "ENGLISH": "We are sorry. We could not stop the {total} Tk in time. Please file a police report (GD) and give your bank a copy. Your bank has all the details.",
}
HELD_FOR_NOW: Texts = {
    "BANGLA": "{held} টাকা এখন শুধু সাময়িকভাবে আটকে আছে। এটি ধরে রাখতে এখনই থানায় জিডি করে কপি ব্যাংকে দিন।",
    "BANGLISH": "{held} taka ekhon shudhu shamoyik bhabe atke ache. Eta dhore rakhte ekhoni thanay GD kore copy bank e din.",
    "ENGLISH": "{held} Tk is held only for now. To keep it, file a police report (GD) right away and give your bank a copy.",
}
SPENT_HONESTLY: Texts = {
    "BANGLA": "আপনার অভিযোগ আমরা পেয়েছি এবং ব্যাংককে সব জানিয়েছি। টাকা এমন অ্যাকাউন্টে গেছে যা নিয়ম অনুযায়ী ফ্রিজ করা যায় না। থানায় জিডি করে কপি ব্যাংকে দিন।",
    "BANGLISH": "Apnar obhijog amra peyechi ebong bank ke shob janiyechi. Taka emon account e geche ja niyom onujayi freeze kora jay na. Thanay GD kore copy bank e din.",
    "ENGLISH": "We have your report and told your bank everything. The money went to an account that the rules don't let us freeze. Please file a police report (GD) and give your bank a copy.",
}
NOT_A_THEFT: Texts = {
    "BANGLA": "আমরা লেনদেনটি দেখেছি। ব্যাংকের রেকর্ডে এটি চুরি বলে মনে হচ্ছে না, তাই কোনো টাকা ফ্রিজ করা হয়নি। পণ্য বা পাওনা নিয়ে সমস্যা হলে যাকে টাকা দিয়েছেন তার সঙ্গে কথা বলুন। নতুন কোনো তথ্য থাকলে আবার লিখুন।",
    "BANGLISH": "Amra lenden ta dekhechi. Bank er record e eta churi mone hocche na, tai kono taka freeze kora hoyni. Ponno ba paona niye shomossa hole jake taka diyechen tar sathe kotha bolun. Notun kono tottho thakle abar likhun.",
    "ENGLISH": "We checked this payment. The bank's records don't show a theft, so we have not frozen any money. If this is about goods or money owed, please talk to the person you paid. Write again if you have new information.",
}
NO_TRANSFER_FOUND: Texts = {
    "BANGLA": "আপনার কথার সঙ্গে মেলে এমন কোনো লেনদেন আমরা পাইনি, তাই কোনো টাকা ফ্রিজ করা হয়নি। লেনদেনের নম্বর (TX-...) পেলে আবার লিখুন।",
    "BANGLISH": "Apnar kothar sathe mele emon kono lenden amra paini, tai kono taka freeze kora hoyni. Lenden er number (TX-...) pele abar likhun.",
    "ENGLISH": "We found no payment that fits what you wrote, so no money was frozen. Please write again if you find the transaction number (TX-...).",
}
RELEASED: Texts = {
    "BANGLA": "আপনার অ্যাকাউন্টের {saved} টাকা ছেড়ে দেওয়া হয়েছে। এখনই ব্যবহার করতে পারবেন। অসুবিধার জন্য দুঃখিত।",
    "BANGLISH": "Apnar account er {saved} taka chere dewa hoyeche. Ekhoni bebohar korte parben. Oshubidhar jonno dukkhito.",
    "ENGLISH": "The {saved} Tk in your account has been released. You can use it now. We are sorry for the trouble.",
}
RELEASE_REFUSED: Texts = {
    "BANGLA": "আপনার অনুরোধ আমরা দেখেছি। টাকার উৎস নিয়ে আপনার কথা ব্যাংকের রেকর্ডের সঙ্গে মেলেনি, তাই টাকা এখন ছাড়া যাচ্ছে না। প্রমাণ (যেমন বেতনের কাগজ) নিয়ে ব্যাংকের শাখায় যোগাযোগ করুন।",
    "BANGLISH": "Apnar onurodh amra dekhechi. Takar utsho niye apnar kotha bank er record er sathe meleni, tai taka ekhon chara jacche na. Proman (jemon beton er kagoj) niye bank er shakhay jogajog korun.",
    "ENGLISH": "We checked your request. What you told us about the money doesn't match the bank's records, so it stays frozen for now. Please take proof, such as a salary paper, to a branch.",
}
NO_FREEZE_FOUND: Texts = {
    "BANGLA": "আপনার নিজের অ্যাকাউন্টে আটকে থাকা কোনো টাকা আমরা পাইনি। অন্য কারও অ্যাকাউন্ট হলে মালিককে নিজে লিখতে হবে।",
    "BANGLISH": "Apnar nijer account e atke thaka kono taka amra paini. Onno karo account hole malik ke nije likhte hobe.",
    "ENGLISH": "We found no frozen money in your own accounts. If this is someone else's account, the owner has to write to us.",
}
REPORT_RECEIVED: Texts = {
    "BANGLA": "আপনার জানানো তথ্য আমরা পেয়েছি এবং ব্যবস্থা নিচ্ছি। গোপনীয়তার নিয়মে অ্যাকাউন্টের তথ্য শুধু মালিককে বলা যায়। মালিককে নিজে তাঁর ব্যাংকে লিখতে বলুন, আর PIN বা কোড কাউকে না দিতে বলুন।",
    "BANGLISH": "Apnar janano tottho amra peyechi ebong bebostha nicchi. Goponiyotar niyome account er tottho shudhu malik ke bola jay. Malik ke nije tar bank e likhte bolun, ar PIN ba code kauke na dite bolun.",
    "ENGLISH": "We have your report and are acting on it. Privacy rules let us share account details only with the owner. Please ask them to write to their bank themselves, and never to share a PIN or a code.",
}
OWNER_ONLY: Texts = {
    "BANGLA": "গোপনীয়তার নিয়মে একটি অ্যাকাউন্টের ব্যালেন্স বা লেনদেন শুধু তার মালিককে জানানো যায়, সম্পর্ক যাই হোক। চুরির সন্দেহ থাকলে মালিককে এখনই নিজে তাঁর ব্যাংকে লিখতে বলুন।",
    "BANGLISH": "Goponiyotar niyome ekta account er balance ba lenden shudhu tar malik ke janano jay, shomporko jai hok. Churir shondeho thakle malik ke ekhoni nije tar bank e likhte bolun.",
    "ENGLISH": "Privacy rules let us share an account's balance or payments only with its owner, whatever the relationship. If you suspect theft, please ask the owner to write to their bank right away.",
}
ALREADY_HANDLED: Texts = {
    "BANGLA": "এই ঘটনাটি আমরা আগেই জেনেছি এবং কাজ শেষ করেছি। ফলাফল অ্যাকাউন্টের মালিককে জানানো হয়েছে।",
    "BANGLISH": "Ei ghotona ta amra agei jenechi ebong kaj shesh korechi. Folafol account er malik ke janano hoyeche.",
    "ENGLISH": "We already know about this and have finished our work on it. The account owner has been told the result.",
}
CANT_ANSWER_YET: Texts = {
    "BANGLA": "আপনার প্রশ্ন আমরা পেয়েছি। এই বিষয়ে এখনই নিশ্চিত উত্তর দিতে পারছি না। অ্যাপে অথবা যেকোনো শাখায় জানতে পারবেন।",
    "BANGLISH": "Apnar proshno amra peyechi. Ei bishoye ekhoni nishchito uttor dite parchi na. App e othoba jekono shakhay jante parben.",
    "ENGLISH": "We have your question, but can't give you a sure answer right now. Please check in the app or at any branch.",
}


def money_result(language: Language, saved: int, total: int, held_for_now: int = 0) -> str:
    temporary = HELD_FOR_NOW[language].format(held=f"{held_for_now:,}")
    if held_for_now and not saved:
        return temporary
    texts = RECOVERED if saved >= total else PARTIAL if saved else LOST
    result = texts[language].format(saved=f"{saved:,}", total=f"{total:,}")
    return f"{result} {temporary}" if held_for_now else result


def released(language: Language, amount: int) -> str:
    return RELEASED[language].format(saved=f"{amount:,}")
