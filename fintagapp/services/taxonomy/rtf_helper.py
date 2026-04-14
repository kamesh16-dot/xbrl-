import re
import html


def html_to_rtf_ascii(html_text):
    if not html_text:
        return r"{\rtf1\ansi\deff0 }"
    text = html.unescape(html_text)
    
    prev_text = None
    max_iterations = 5
    iteration = 0
    while text != prev_text and iteration < max_iterations:
        prev_text = text
        text = html.unescape(text)
        iteration += 1
    
    text = re.sub(r'<br\s*/?>', r'\\line ', text, flags=re.IGNORECASE)
    text = re.sub(r'</p>', r'\\par ', text, flags=re.IGNORECASE)
    text = re.sub(r'</div>', r'\\par ', text, flags=re.IGNORECASE)
    text = re.sub(r'</tr>', r'\\par ', text, flags=re.IGNORECASE)
    text = re.sub(r'</li>', r'\\par ', text, flags=re.IGNORECASE)
    text = re.sub(r'</h[1-6]>', r'\\par ', text, flags=re.IGNORECASE)
    
    text = re.sub(r'<b>(.*?)</b>', r'\\b \1\\b0 ', text, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r'<strong>(.*?)</strong>', r'\\b \1\\b0 ', text, flags=re.IGNORECASE | re.DOTALL)
    
    text = re.sub(r'<i>(.*?)</i>', r'\\i \1\\i0 ', text, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r'<em>(.*?)</em>', r'\\i \1\\i0 ', text, flags=re.IGNORECASE | re.DOTALL)
    
    text = re.sub(r'<u>(.*?)</u>', r'\\ul \1\\ul0 ', text, flags=re.IGNORECASE | re.DOTALL)
    
    text = re.sub(r'<style[^>]*>.*?</style>', '', text, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r'<script[^>]*>.*?</script>', '', text, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r'<[^>]+>', '', text)
    
    text = re.sub(r'[ \t]+', ' ', text)
    
    text = re.sub(r'\n\s*\n', r'\\par\\par ', text)
    text = re.sub(r'\n', r'\\line ', text)
    
    text = re.sub(r' *(\\par|\\line) *', r'\1 ', text)
    
    placeholders = {}
    rtf_controls = [
        r'\\par', r'\\line', r'\\b0', r'\\b', r'\\i0', r'\\i', r'\\ul0', r'\\ul'
    ]
    
    for i, ctrl in enumerate(rtf_controls):
        placeholder = f"__RTF_CTRL_{i}__"
        placeholders[placeholder] = ctrl
        text = text.replace(ctrl, placeholder)
    
    text = text.replace('\\', '\\\\')
    text = text.replace('{', '\\{')
    text = text.replace('}', '\\}')
    
    for placeholder, ctrl in placeholders.items():
        text = text.replace(placeholder, ctrl)
    unicode_map = {
        '\u2018': "'",   
        '\u2019': "'",  
        '\u201c': '"',  
        '\u201d': '"',  
        '\u2013': '-',  
        '\u2014': '--', 
        '\u2026': '...', 
        '\u00a0': ' ',   
        '\u00b7': '*',  
        '\u2022': '*',  
        '\u00ae': '(R)',
        '\u00a9': '(C)', 
        '\u2122': '(TM)', 
    }
    
    for unicode_char, ascii_equiv in unicode_map.items():
        text = text.replace(unicode_char, ascii_equiv)

    ascii_text = ""
    for char in text:
        if ord(char) < 128:
            ascii_text += char
        else:
            ascii_text += f"\\u{ord(char)}?"
    
    text = ascii_text
    rtf = (
        r"{\rtf1\ansi\ansicpg1252\deff0"
        r"{\fonttbl{\f0\fswiss\fcharset0 Arial;}}"
        r"{\colortbl;\red0\green0\blue0;}"
        r"\viewkind4\uc1\pard\f0\fs20 "
        + text.strip()
        + r"\par}"
    )
    
    return rtf


def create_cdata_text(content):
    return f"<![CDATA[{content}]]>"