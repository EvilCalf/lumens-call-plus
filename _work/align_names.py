r"""Align the card/series names in the translations with NAME_INDEX.md: where the English text names a card and
the translation does not use the name the game shows for it.

    python\python.exe _work\align_names.py --report   one line per mismatch, with the 「」 names the translation used
    python\python.exe _work\align_names.py            apply: English names left → 「中文」, then the pairs below
    add --partial to either: also a short name left in English ("Ash Blossom") whose card names all have one
    Chinese name (Ash Blossom & Joyous Spring → 「灰流丽」); --report lists them in _work/align_partial.tsv

Pass 1 replaces a full English card name the translation kept. Pass 2 (ALIASES) replaces the other Chinese
renderings found in review with the game's name; only in entries whose English names that card.
"""
import json, re, sys
from pathlib import Path

ROOT = str(Path(__file__).resolve().parents[1])
sys.path.insert(0, ROOT)
sys.path.insert(0, ROOT + r"\_work")
from lumens_zh import dicts, tables
from bake_series import series_terms
import name_index as ni

# English name -> other Chinese renderings the translations used for it (found in review)
ALIASES = {
    "Emergency Provisions": ["紧急食粮"], "Dust Tornado": ["砂尘龙卷"], "Dark Magic Attack": ["黑魔术"],
    "Harpie Channeler": ["鹰身女郎的引导者"], "Hysteric Sign": ["歇斯底里的印记"], "Upstart Goblin": ["暴发户哥布林"],
    "Forbidden Crown": ["禁忌王冠", "禁忌之冠"], "Gigobyte": ["吉格字节"], "Red-Eyes Toon Dragon": ["卡通真红眼黑龙"],
    "Onomatopickup": ["拟声捡取"], "Zubaba": ["刷刷刷"], "Clear Wing Synchro Dragon": ["清风翼同调龙", "透明翼同调龙"],
    "Il Blud": ["伊尔·布鲁德"], "Uni-Zombie": ["不死之独角兽"], "Master Hyperion": ["大天使 许珀里翁"],
    "The Gates of Dark World": ["暗黑界的门"], "Skull Guardian": ["骷髅守护者"], "Ultimate Offering": ["血之代价"],
    "White Magician Pikeru": ["白魔导士 皮凯尔"], "Fire Princess": ["火焰公主"], "Terraforming": ["地形改造"],
    "Instant Fusion": ["速攻融合"], "Elder Entity Norden": ["古神 诺登"], "Panzer Dragon": ["铁甲龙"],
    "The Legendary Exodia Incarnate": ["艾克佐迪亚化身"], "Obliterate!!!": ["艾克佐迪亚的怒焰"],
    "Break the Seal": ["封印解除"], "Chaos Dragon Levianeer": ["混沌龙 混沌利维坦"], "Fire Hand": ["火焰之手"],
    "Ice Hand": ["冰之手"], "Prominence Hand": ["日珥之手"], "Armageddon Knight": ["终末骑士"],
    "Dark Grepher": ["暗黑格雷法"], "Dark Armed Dragon Punisher": ["暗黑武装龙·惩罚者"], "Toy Vendor": ["玩具售货机"],
    "Red Nova Dragon": ["红莲新星龙"], "Dracotail Arthalion": ["龙尾 阿瑟利昂"], "March of the Monarchs": ["帝王的进军"],
    "Lair of Darkness": ["暗黑之巢"], "Ashtra": ["阿修罗"], "Albaz": ["阿尔巴斯"], "De-Spell": ["魔法解除"],
    "Block Attack": ["攻击封印"], "Banner of Courage": ["勇气之旗印"], "Reinforcements": ["增援"],
    "Level Eater": ["等级吞噬者"], "Card of Demise": ["命运的抽卡"], "Nekroz of Trishula": ["遗式的三叉龙"],
    "Shooting Star Dragon": ["流天类星龙"], "Arcanite Magician/Assault Mode": ["秘奥义魔术师/爆裂体"],
    "Odd-Eyes Raging Dragon": ["异色眼暴怒龙"], "Arcana Force XXI - The World": ["秘仪之力XXI-世界"],
    "Nitro Unit": ["氮素单元"], "Chaos Summoning Beast": ["混沌召唤神"], "Dark Summoning Beast": ["暗黑召唤神"],
    "Dark Magical Circle": ["黑魔术阵"], "Raider's Wing": ["急袭猛禽之翼"], "Starving Venom Fusion Dragon": ["饥饿毒液融合龙"],
    "Big Shield Gardna": ["巨盾守卫战士"], "Gene-Warped Warwolf": ["基因变异狼人"], "Mystical Elf": ["神秘的妖精 精灵"],
    "Stop Defense": ["停止防御"], "Lumen, the Last Light": ["最后之光·卢门"], "Speed Warrior": ["速攻士"],
    "Quillbolt Hedgehog": ["刺针猬"], "Trishula, the Dragon of Icy Imprisonment": ["冰结界之龙 三叉龙"],
    # series names in titles and descriptions
    "Atlantean": ["亚特兰蒂斯"], "Aquaactress": ["水族馆女演员", "水族馆演员"], "Paleozoic": ["古生代"],
    "Nemeses": ["宿敌"], "Diabellstar": ["迪亚贝尔斯塔"], "Monarch": ["帝"], "Clear Wing": ["清透翼", "透明之翼龙"],
    "Virtual World": ["电脑网"], "Lair of Darkness": ["暗黑巢穴"], "Dragonmaid": ["龙女仆"],
    "Infinitrack": ["无限履带"], "Tearlaments": ["珠泪哀歌"], "Primite": ["原始"], "Stellarknight": ["星圣骑士"],
    "Magistus": ["魔导兽"], "Dark Magician": ["黑魔导"], "Fiendsmith": ["恶魔铁匠"],
    "Ojama Tokens": ["「扰乱」 Token"], "Super Vehicroid Jumbo Drill": ["超级载具机人 巨型钻头"],
    "Super Vehicroid - Stealth Union": ["超级载具机人-隐形联合"], "Burst Stream of Destruction": ["灭之爆裂疾风弹"],
    "Armed Dragon": ["仪式龙"],
}
# names NAME_INDEX matches that are ordinary words, titles or something else in these texts (never replaced)
NOT_NAMES = {
    "Backfire", "Gatekeeper", "The Crimson King", "Condemned Witch", "Overdrive", "Chaos Angel", "Rebellion",
    "Golden Land", "Promotion", "Return", "Sparks", "Supply", "Surface", "Domain of the True Monarchs", "Inferno",
    "True King", "Divine Dragon Token", "Spring", "Lightsworn Judgment", "Tenpai Dragon", "Armed Dragon Thunder LV3",
    "Vehicroid", "Vampire Grace", "Advanced Dark", "Ultimate Crystal", "Realm of Light", "Goblin Biker", "Red Nova",
    "Max Metalmorph", "Dark Time Wizard", "Dragon Mastery", "Underdog", "Dark Room of Nightmare", "Firewall",
    "Salvage", "Crimson Dragon", "Majestic", "Prohibition", "Light of Judgment", "Mind Over Matter", "Sinful Spoils",
    "Super Critical", "Volcanic Eruption", "Question", "Reload", "Cold Feet", "Slot Machine", "Honest",
    "Duel Academy", "Big Eye", "Horn of Heaven",
    # names the translations render another accepted way: Utopia 希望皇, Eldlich 黄金卿, Super Quantum 超级量子
    "Utopia", "Eldlich", "Super Quantum", "Simorgh", "Yellow Gadget", "Eldlixir", "Reinforcements", "Storm",
    # short for a longer card the translation names (Darklord Contact, Red-Eyes Darkness Metal Dragon)
    "Contact", "Metal Dragon",
    # "Black Meteor Dragon" in the Red-Eyes deck is Red-Eyes Black Meteor Dragon, not Meteor Dragon
    "Meteor Dragon",
    # short names --partial would take for the wrong card: Rust the language, Songs (not Songs of the Dominators)
    "Rust", "Songs",
}


def paths():
    out = [p for p in tables.files("content") if p.stem != tables.UNUSED]
    return out + [dicts.TRANSLATIONS / f"{n}.json" for n in ("ui", "host", "common")]


def short_name(run, lex, cache):
    """The one Chinese name of the cards ``run`` is a short name of ("Nibiru" → 原始生命态 尼比鲁), or None."""
    if run not in cache:
        zh = {lex[c][0] for c in ni.candidates(run, lex) if c not in NOT_NAMES}
        cache[run] = zh.pop() if len(zh) == 1 else None
    return cache[run]


def main():
    report = "--report" in sys.argv
    partial = "--partial" in sys.argv
    short_cache, partial_rows = {}, []
    lex = ni.lexicon()
    fields = dicts.load_translations("fields")
    unquoted = set(series_terms({en: zh for en, (zh, src) in lex.items() if src == "fields.json"}))
    known_zh = {ni.norm(zh) for zh, _ in lex.values()}
    try:
        field_changes = {k: v[0] for k, v in json.load(open(ROOT + r"\_work\fields_desc_changes.json",
                                                              encoding="utf-8")).items()}
    except OSError:
        field_changes = {}
    total, rows = 0, []
    for path in paths():
        data = json.loads(path.read_text(encoding="utf-8"))
        changed = 0
        for en, zh in data.items():
            if not isinstance(zh, str) or not ni.CJK.search(zh):
                continue
            new = zh
            for name in ni.mentions(en, lex, unquoted):
                if name in NOT_NAMES:
                    continue
                want = lex[name][0]
                alts = {want, fields.get(name, want)}
                if any(ni.norm(a) in ni.norm(new) for a in alts):
                    continue
                quoted = lambda s: s if "「" in s else "「" + s + "」"
                # pass 1: the English name itself, quoted or not
                pat = re.compile(r"[「『\"“']?(?<![A-Za-z])" + re.escape(name) + r"(?![A-Za-z])[」』\"”']?")
                if pat.search(new):
                    new = pat.sub(lambda m: quoted(want), new)
                    continue
                # pass 2: a rendering found in review (「alt」 when quoted somewhere, else the bare words)
                for alt in ALIASES.get(name, ()):
                    if "「" + alt + "」" in new:
                        new = new.replace("「" + alt + "」", quoted(want))
                        break
                    if alt in new:
                        new = new.replace(alt, quoted(want))
                        break
                else:
                    # a series name fields_from_desc.py changed: its old value, quoted or as the whole text
                    old = field_changes.get(name)
                    if old and ("「" + old + "」" in new or new == old):
                        new = want if new == old else new.replace("「" + old + "」", quoted(want))
                        continue
                    if report:
                        spans = [s for s in re.findall(r"「([^」]+)」", new) if ni.norm(s) not in known_zh]
                        rows.append(f"{path.stem}\t{name}\t{want}\t{' '.join(spans) or '-'}\t{zh[:90]}")
            # pass 3: any full card name still in English (also ones the English text names another way)
            for run in set(ni.leftovers(new)):
                hit = lex.get(run)
                if hit is None or run in NOT_NAMES or run in dicts.NOT_CARDS or run in ni.KEEP:
                    continue
                if hit[1] == "fields.json" and run not in unquoted:
                    continue
                pat = re.compile(r"[「『\"“']?(?<![A-Za-z\-])" + re.escape(run) + r"(?![A-Za-z\-])[」』\"”']?")
                new = pat.sub(lambda m: hit[0] if "「" in hit[0] else "「" + hit[0] + "」", new)
            # pass 4 (--partial): a short name of exactly one card (or cards sharing one Chinese name)
            if partial:
                for run in sorted(set(ni.leftovers(new)), key=len, reverse=True):
                    if run in lex or run in NOT_NAMES or run in dicts.NOT_CARDS or run in ni.KEEP:
                        continue
                    want = short_name(run, lex, short_cache)
                    if want is None:
                        continue
                    pat = re.compile(r"[「『\"“']?(?<![A-Za-z\-])" + re.escape(run) + r"(?![A-Za-z\-])[」』\"”']?")
                    if pat.search(new):
                        partial_rows.append(f"{path.stem}\t{run}\t{want}\t{en[:120]}")
                        new = pat.sub(lambda m: "「" + want + "」", new)
            new = re.sub(r"(?<=[\u4e00-\u9fff，。；：、（）]) +(?=「)|(?<=」) +(?=[\u4e00-\u9fff，。；：、（）])", "", new)
            if new != zh:
                data[en] = new
                changed += 1
        if changed and not report:
            path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="")
            print(f"{path.name}: {changed}")
            total += changed
    if report:
        out = ROOT + r"\_work\align_report.tsv"
        open(out, "w", encoding="utf-8").write("\n".join(sorted(set(rows), key=rows.index)) + "\n")
        print(out, len(set(rows)))
        if partial:
            out = ROOT + r"\_work\align_partial.tsv"
            open(out, "w", encoding="utf-8").write("\n".join(partial_rows) + "\n")
            print(out, len(partial_rows))
    else:
        print("entries", total)


if __name__ == "__main__":
    main()
