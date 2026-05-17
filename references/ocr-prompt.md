# OCR Prompt Strategy

## LightOnOCR is promptless

`LightOnOCR-2-1B-bbox` is a fine-tuned vision-language model that does **not** require a text prompt. It is trained exclusively for image-to-markdown conversion. When calling the model, send only the image in the request — no system prompt, no user text.

### API request shape

```
POST /v1/chat/completions
{
  "model": "OCR_BBOX_4_8",
  "messages": [{
    "role": "user",
    "content": [
      {"type": "image_url", "image_url": {"url": "data:image/png;base64,..."}}
    ]
  }],
  "stream": true,
  "temperature": 0.2,
  "top_p": 0.9,
  "max_tokens": 1536
}
```

## Expected output format

The model outputs markdown with inline bounding-box annotations. Each detected text region is followed by a bbox in normalized [0,1000] coordinates:

```
Some text paragraph.

![image](image_1.png)97,104,806,563

More text.
```

Where `97,104,806,563` is `x1,y1,x2,y2` in [0,1000].

Key characteristics:
- Bboxes may span multiple lines of text (the model groups nearby text)
- Coordinates are relative to the **original image dimensions**, normalized to 0-1000
- Images without detected text produce no bbox annotations
- The `image_N.png` index increments per detection on a page
