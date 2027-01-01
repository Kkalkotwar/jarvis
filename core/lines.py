"""The fixed lines JARVIS says itself (no model involved), in Hindi and Marathi.

30 Dec: in the middle of a Hindi conversation came "Sorry, I didn't catch that.
Could you say it again?" in English. Every line is written in English where it's
used; `translated` finds it here by its words and gives it in the language the
replies are in. A line that isn't here stays English. JARVIS speaks of itself in
the masculine. {parts} are carried over as they are.
"""
from __future__ import annotations

import functools
import re

_H, _M = "hindi", "marathi"

LINES: dict[str, dict[str, str]] = {
    "To be sure it's you, say that again with a few more words.": {
        _H: "यह आप ही हैं, यह पक्का करने के लिए थोड़ा और लंबा बोलकर दोहराइए।",
        _M: "तुम्हीच आहात याची खात्री करण्यासाठी थोडं मोठं वाक्य परत बोला."},
    "It's a bit loud here. Could you say that again?": {
        _H: "यहाँ थोड़ा शोर है। एक बार फिर बोलेंगे?", _M: "इथे थोडा आवाज आहे. परत एकदा सांगाल का?"},
    "Sorry, I didn't catch that. Could you say it again?": {
        _H: "माफ़ कीजिए, ठीक से सुन नहीं पाया। एक बार फिर बोलेंगे?",
        _M: "माफ करा, नीट ऐकू आलं नाही. परत एकदा सांगाल का?"},
    "Sorry, was that a yes or a no?": {
        _H: "माफ़ कीजिए, वह हाँ था या ना?", _M: "माफ करा, ते हो होतं की नाही?"},
    "I didn't catch a yes, so I'll leave it.": {
        _H: "मुझे हाँ सुनाई नहीं दिया, तो मैं इसे रहने देता हूँ।", _M: "मला हो ऐकू आलं नाही, म्हणून मी ते राहू देतो."},
    "To be sure it's you, please say: yes, go ahead.": {
        _H: "यह आप ही हैं, यह पक्का करने के लिए कहिए: हाँ, आगे बढ़ो।",
        _M: "तुम्हीच आहात याची खात्री करण्यासाठी म्हणा: हो, पुढे जा."},
    "All right, not like that.": {_H: "ठीक है, वैसे नहीं।", _M: "बरं, तसं नको."},
    "Bye for now.": {_H: "फिर मिलेंगे।", _M: "पुन्हा भेटू."},
    "Of course. Say {name} when you need me.": {
        _H: "ज़रूर। जब ज़रूरत हो, {name} बोलिएगा।", _M: "नक्की. गरज लागली की {name} म्हणा."},
    "Standing by, {addr}.": {_H: "मैं यहीं हूँ, {addr}।", _M: "मी इथेच आहे, {addr}."},
    "Yes?": {_H: "जी?", _M: "हो?"},
    "Yes, {addr}?": {_H: "जी, {addr}?", _M: "हो, {addr}?"},
    "My {service} credit has run out, {addr}. Top it up and I'm back.": {
        _H: "{addr}, मेरा {service} का क्रेडिट ख़त्म हो गया है। उसे भर दीजिए, मैं वापस आ जाऊँगा।",
        _M: "{addr}, माझं {service} चं क्रेडिट संपलं आहे. ते भरा, म्हणजे मी परत येतो."},
    "I've reached the spending limit on my OpenRouter key, {addr}. Raise it there and I'm back.": {
        _H: "{addr}, मेरी ओपन राउटर की खर्च की सीमा पूरी हो गई है। उसे बढ़ा दीजिए, मैं वापस आ जाऊँगा।",
        _M: "{addr}, माझी ओपन राउटरची खर्चाची मर्यादा संपली आहे. ती वाढवा, म्हणजे मी परत येतो."},
    "Context cleared.": {_H: "पिछली बातचीत भुला दी।", _M: "मागचं बोलणं विसरलो."},
    # -- meeting somebody (Jarvis._learn_voice) --
    "{name}, I'd keep a few numbers that describe your voice, only on this laptop, so I can know you by it. "
    "You can have them deleted whenever you like. Is that all right with you?": {
        _H: "{name}, आपकी आवाज़ को पहचानने के लिए मैं उसके कुछ नंबर सिर्फ़ इसी लैपटॉप पर रखूँगा। "
            "आप जब चाहें उन्हें मिटवा सकते हैं। क्या यह आपको ठीक लगता है?",
        _M: "{name}, तुमचा आवाज ओळखण्यासाठी मी त्याचे काही आकडे फक्त याच लॅपटॉपवर ठेवीन. "
            "हवं तेव्हा ते काढून टाकता येतील. चालेल का?"},
    "I need to hear that from {name}.": {_H: "यह मुझे {name} से ही सुनना है।", _M: "हे मला {name} यांच्याकडूनच ऐकायचं आहे."},
    "No problem. I haven't kept anything.": {_H: "कोई बात नहीं। मैंने कुछ नहीं रखा।", _M: "काही हरकत नाही. मी काहीच ठेवलं नाही."},
    "I couldn't hear that well enough, so I haven't kept anything.": {
        _H: "मुझे ठीक से सुनाई नहीं दिया, इसलिए मैंने कुछ नहीं रखा।", _M: "मला नीट ऐकू आलं नाही, म्हणून मी काहीच ठेवलं नाही."},
    "Of course. {name}, one question first.": {
        _H: "ज़रूर। {name}, पहले एक सवाल।", _M: "नक्की. {name}, आधी एक प्रश्न."},
    "{name} has your access from the moment I know their voice. {other}, one question first.": {
        _H: "जैसे ही मैं {name} की आवाज़ पहचान लूँगा, उन्हें आपका पूरा एक्सेस मिल जाएगा। {other}, पहले एक सवाल।",
        _M: "मी {name} यांचा आवाज ओळखू लागलो की त्यांना तुमचा पूर्ण अ‍ॅक्सेस मिळेल. {other}, आधी एक प्रश्न."},
    "Done. Lovely to meet you, {name}.": {_H: "हो गया। आपसे मिलकर अच्छा लगा, {name}।", _M: "झालं. भेटून आनंद झाला, {name}."},
    "Done. From now on I'll know your voice, {name}, and you have full access.": {
        _H: "हो गया। {name}, अब से मैं आपकी आवाज़ पहचानूँगा, और आपके पास पूरा ऐक्सेस है।",
        _M: "झालं. {name}, आतापासून मी तुमचा आवाज ओळखेन, आणि तुम्हाला पूर्ण ऍक्सेस आहे."},
    "Thank you. Please say after me: {line}": {_H: "धन्यवाद। मेरे बाद बोलिए: {line}", _M: "धन्यवाद. माझ्यानंतर म्हणा: {line}"},
    "The weather has been lovely this week.": {_H: "इस हफ़्ते मौसम बहुत अच्छा रहा है।", _M: "या आठवड्यात हवा खूप छान होती."},
    "I'd like a cup of tea and something sweet.": {_H: "मुझे एक कप चाय और कुछ मीठा चाहिए।", _M: "मला एक कप चहा आणि काहीतरी गोड हवंय."},
    "My favourite film is a very old one.": {_H: "मेरी पसंदीदा फ़िल्म बहुत पुरानी है।", _M: "माझा आवडता चित्रपट खूप जुना आहे."},
    "See you all again next weekend, I hope.": {
        _H: "उम्मीद है अगले हफ़्ते फिर सबसे मिलेंगे।", _M: "पुढच्या आठवड्यात पुन्हा सगळे भेटू अशी आशा आहे."},
    # -- when something goes wrong (Brain._end_turn) --
    "I couldn't reach my model just now, {addr}. Ask me again in a moment.": {
        _H: "अभी मेरा मॉडल जवाब नहीं दे रहा, {addr}। थोड़ी देर में फिर पूछिए।",
        _M: "आत्ता माझं मॉडेल उत्तर देत नाहीये, {addr}. थोड्या वेळाने परत विचारा."},
    "Sorry, {addr}, I lost the connection there.": {_H: "माफ़ कीजिए, {addr}, बीच में कनेक्शन टूट गया।", _M: "माफ करा, {addr}, मध्येच कनेक्शन तुटलं."},
    "I didn't get an answer back that time, {addr}. Ask me again.": {
        _H: "इस बार जवाब नहीं आया, {addr}। एक बार फिर पूछिए।", _M: "यावेळी उत्तर आलं नाही, {addr}. परत एकदा विचारा."},
    "I fumbled that one, {addr}: my request to a tool came out garbled. Ask me again.": {
        _H: "यह मुझसे गड़बड़ हो गई, {addr}। एक बार फिर कहिए।", _M: "माझ्याकडून गडबड झाली, {addr}. परत एकदा सांगा."},
    "I kept coming back to the same place on that one, {addr}. Could you put it another way?": {
        _H: "इसमें मैं बार-बार वहीं अटक गया, {addr}। इसे दूसरी तरह से कहेंगे?",
        _M: "यात मी सारखा तिथेच अडकलो, {addr}. वेगळ्या शब्दांत सांगाल का?"},
}


@functools.lru_cache(maxsize=1)
def _patterns() -> list:
    out = []
    for line in LINES:
        parts = re.split(r"\{(\w+)\}", line)
        out.append((re.compile("".join(re.escape(p) if i % 2 == 0 else f"(?P<{p}>.{{0,200}}?)" for i, p in enumerate(parts)),
                               re.S), line))
    return out


def translated(text: str, language: str, address=None) -> str:
    """`text` in `language`, when it's one of LINES; else as it is. `address`
    turns "Sir" into the form that language writes."""
    if language not in (_H, _M) or not text:
        return text
    for pattern, line in _patterns():
        m = pattern.fullmatch(text.strip())
        if m:
            fill = m.groupdict()
            if "addr" in fill and address is not None:
                fill["addr"] = address(fill["addr"])
            if "line" in fill:
                fill["line"] = translated(fill["line"], language, address)
            return LINES[line][language].format(**fill)
    return text
