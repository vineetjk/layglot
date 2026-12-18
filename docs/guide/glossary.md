# Glossaries

A glossary is a list of terms with the English you want for each. Layglot uses it two ways:

1. When a whole label matches a term (apart from part numbers and codes), the glossary's English is used directly and the model is not asked.
2. For every other label, matching terms are given to the model as preferred translations.

So the same term reads the same way on every sheet, and most standard labels on a drawing cost no model call at all.

## The built-in electrical glossary

`electrical` is on by default. It has about 200 Chinese terms from electrical drawings:

| Chinese | English |
| --- | --- |
| 断路器 | Circuit breaker |
| 中间继电器 | Auxiliary relay |
| 端子排 | Terminal block |
| 主回路 | Main circuit |
| 控制回路 | Control circuit |

The full list is [`src/layglot/glossaries/electrical-zh-en.csv`](https://github.com/vineetjk/layglot/blob/main/src/layglot/glossaries/electrical-zh-en.csv).

## Your own glossary

A CSV file with one `source,target` per line. Lines starting with `#` are comments.

```csv
# my-terms.csv
变频器,VFD
柜体,Enclosure
急停,E-stop
```

```bash
layglot translate panel.pdf --glossary electrical,my-terms.csv   # built-in, then yours on top
layglot translate panel.pdf --glossary my-terms.csv              # only yours
layglot translate panel.pdf --glossary none
```

When two lists have the same term, the one named later wins, so put your files after `electrical`. On a server, set `LAYGLOT_GLOSSARY` to paths the server can read.

The built-in list is open to improvement: corrections and new terms are welcome as pull requests.
