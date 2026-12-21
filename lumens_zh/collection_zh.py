"""Translate collection text assembled in the client."""

def localize_collection(filename, source):
    """Localize display strings in collection bundles. Return text and edit count."""
    if filename.startswith("Collection-"):
        replacements = [
            ("${s[e].title}s · ", "${s[e].title} · "),
            ("[S.earned,` / `,S.total,` unlocked`]", "[S.earned,`/`,S.total,` 已解锁`]"),
            ("[S.earned,` of `,S.total,` unlocked`]", "[S.earned,`/`,S.total,` 已解锁`]"),
            ("c(e,C,n)}解锁`:e.hint]", "c(e,C,n)}解锁`:e.mark===`victory`?`使用${C(e.core_id)}核心获胜`:e.mark===`hard`?`使用${C(e.core_id)}核心在困难难度获胜`:e.hint]"),
        ]
    elif filename.startswith("gridModel-"):
        replacements = [
            ("return`Victory`", "return`胜利`"),
            ("return`Morrghal`", "return`莫尔加尔`"),
            ("?`Morrghal`:", "?`莫尔加尔`:"),
            ("one:`a relic`,many:`relics`", "one:`一个遗物`,many:`遗物`"),
            ("one:`a card upgrade`,many:`card upgrades`", "one:`一项卡牌强化`,many:`卡牌强化`"),
            ("one:`a special encounter`,many:`special encounters`", "one:`一次特殊遭遇`,many:`特殊遭遇`"),
            ("function l(e){return e.length<=1?e[0]??``:`${e.slice(0,-1).join(`, `)} and ${e[e.length-1]}`}", "function l(e){return e.join(`、`)}"),
            ("return`${a(e.mark,n)} with ${t(e.core_id)}`", "return`${t(e.core_id)}核心的${a(e.mark,n)}标记`"),
            (" (${i.join(`, `)})", "（${i.join(`、`)}）"),
        ]
    else:
        return source, 0
    count = 0
    for before, after in replacements:
        count += source.count(before)
        source = source.replace(before, after)
    return source, count
