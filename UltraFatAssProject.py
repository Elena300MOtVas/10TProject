from pathlib import Path
import matplotlib.image as mpimg
from matplotlib.offsetbox import AnnotationBbox, OffsetImage
import matplotlib.pyplot as plt
import networkx as nx
import pandas as pd
import statistics
import zipfile
import io


class Analyzer:
  logos_file = {
      "Т-Банк": "logos/TBank.png",
      "Альфа-Банк": "logos/Alpha.jpg",
      "Сбербанк": "logos/Sber.jpg",
      "ВТБ": "logos/VTB.png",
      "Газпромбанк": "logos/Gaz.jpg",
      "Райффайзенбанк": "logos/Raif.png",
      "Озон Банк": "logos/Ozon.png",
      "Совкомбанк": "logos/SovCom.png",
      "Яндекс Банк": "logos/Yand.png",
      "Другое": "logos/ETC.png",
  }

  def __init__(self, logos=None):
    self.logos = dict(self.logos_file)
    if logos:
      self.logos.update(logos)
    self.logos.setdefault("Другое", "logos/ETC.png")
    self.G = nx.DiGraph()

  def load_from_excel(self, filepath):
    df = pd.read_excel(filepath)
    for info in df.values.tolist():
      src = (info[0], info[1])
      dst = (info[2], info[3])
      amount = info[4]

      if src not in self.G:
        self.G.add_node(src)
      if dst not in self.G:
        self.G.add_node(dst)

      if self.G.has_edge(src, dst):
        self.G[src][dst]["weight"] += amount
        self.G[src][dst]["count"] = self.G[src][dst].get("count", 1) + 1
      else:
        self.G.add_edge(src, dst, weight=amount, count=1)

  def _load_logo_image(self, logo_file):
      logo_path = Path(logo_file)

      # 1. Обычный файл на диске
      if logo_path.exists() and logo_path.is_file():
          return mpimg.imread(logo_path)

      # 2. Путь вида "logos.zip/sber.png" или "dir/logos.zip/sub/sber.png"
      for parent in logo_path.parents:
          if parent.suffix.lower() == ".zip" and parent.exists():
              member = logo_path.relative_to(parent).as_posix()
              with zipfile.ZipFile(parent, "r") as zf:
                  if member in zf.namelist():
                      return mpimg.imread(io.BytesIO(zf.read(member)))

      # 3. Если сам logo_file указывает на .zip — берём первую картинку внутри архива
      if logo_path.suffix.lower() == ".zip" and logo_path.exists():
          with zipfile.ZipFile(logo_path, "r") as zf:
              img_names = [
                  n
                  for n in zf.namelist()
                  if n.lower().endswith((".png", ".jpg", ".jpeg", ".webp"))
                     and not n.startswith("__MACOSX")
              ]
              if img_names:
                  return mpimg.imread(io.BytesIO(zf.read(img_names[0])))

      return None
  def get_max_cycle_len(self, min_len=3, max_len=6):
    n_people = len({node[0] for node in self.G.nodes()})
    total_tx = sum(data.get("count", 1) for _, _, data in self.G.edges(data=True))
    return max(
        min_len,
        min(
            max_len,
            round(0.4 * n_people - (1 if total_tx / max(n_people, 1) > 4 else 0)),
        ),
    )

  def find_in_cycles(self, max_len=None):
    if max_len is None:
      max_len = self.get_max_cycle_len()

    cycles = [c for c in nx.simple_cycles(self.G) if len(c) <= max_len]
    cycle_counts = {node: 0 for node in self.G.nodes()}

    for cycle in cycles:
      for node in cycle:
        cycle_counts[node] += 1

    ranked_nodes = sorted(
        cycle_counts.items(), key=lambda x: x[1], reverse=True
    )
    return cycles, ranked_nodes

  def analyze_candidates(self, max_len=None):
    _, cycle_ranking = self.find_in_cycles(max_len=max_len)
    cycle_map = dict(cycle_ranking)
    results = []

    for node in self.G.nodes():
      in_d = self.G.in_degree(node)
      out_d = self.G.out_degree(node)
      c_cnt = cycle_map.get(node, 0)
      in_w = self.G.in_degree(node, weight="weight")
      out_w = self.G.out_degree(node, weight="weight")
      in_skew = max(0, in_d - out_d)
      out_heavy_penalty = 5 if out_w > in_w * 2 else 0
      score = in_skew * 7+ c_cnt * 4+ (in_w + out_w) * 1e-5- out_heavy_penalty
      results.append({
          "node": node,
          "score": score,
          "in_d": in_d,
          "in_w": in_w,
          "out_d": out_d,
          "out_w": out_w,
          "c_cnt": c_cnt,
      })

    results.sort(
        key=lambda r: (r["score"], r["in_w"] + r["out_w"]),
        reverse=True,
    )
    return results

  def print_report(self, results=None, k=1):
      if results is None:
          results = self.analyze_candidates()

      scores = [r["score"] for r in results]
      if len(scores) >= 2:
          mean_score = statistics.mean(scores)
          std_score = statistics.stdev(scores)
          threshold = mean_score + k * std_score if std_score > 0 else float("inf")
      else:
          threshold = float("inf")

      for r in results:
          person, bank = r["node"]
          flag = " - БОЛЬШАЯ ВЕРОЯТНОСТЬ !!!" if r["score"] > threshold else ""
          print(f"{str(person).upper()} ({bank})")
          print(f"вероятность: {r['score']:.2f}{flag}\nполучений: {r['in_d']} (сумма: {r['in_w']}),\nотправлений: {r['out_d']} (сумма: {r['out_w']}),\nциклов: {r['c_cnt']}")
          print()

  def draw(self, pos=None, icon_size=26, figsize=(8, 5), rad=0.18):
    if pos is None:
      pos = nx.circular_layout(self.G)

    fig, ax = plt.subplots(figsize=figsize)
    # 1. Невидимые узлы
    nx.draw_networkx_nodes(self.G, pos, node_size=1800, alpha=0.0, ax=ax)

    # 2. Рёбра: одиночные — прямые, встречные — разводим дугами
    edges = set(self.G.edges())
    bidirectional_edges = [(u, v) for (u, v) in edges if (v, u) in edges]
    single_edges = [(u, v) for (u, v) in edges if (v, u) not in edges]

    nx.draw_networkx_edges(
        self.G,
        pos,
        edgelist=single_edges,
        arrows=True,
        arrowsize=18,
        min_source_margin=24,
        min_target_margin=24,
        ax=ax,
    )
    nx.draw_networkx_edges(
        self.G,
        pos,
        edgelist=bidirectional_edges,
        connectionstyle=f"arc3,rad={rad}",
        arrows=True,
        arrowsize=10,
        min_source_margin=24,
        min_target_margin=24,
        ax=ax,
    )

    for node, (x, y) in pos.items():
      person_name, bank_name = node
      logo_file = self.logos.get(bank_name, self.logos["Другое"])
      logo_path = Path(logo_file)

      if logo_path.exists():
        img = mpimg.imread(logo_path)
        h, w = img.shape[:2]
        zoom = icon_size / max(h, w)

        imagebox = OffsetImage(img, zoom=zoom)
        ab = AnnotationBbox(imagebox, (x, y), frameon=False)
        ax.add_artist(ab)

      ax.annotate(
          str(person_name),
          xy=(x, y),
          xytext=(0, -(icon_size * 0.5 + 8)),
          textcoords="offset points",
          ha="center",
          va="top",
          fontsize=8,
          bbox=dict(
              boxstyle="round,pad=0.15", fc="white", ec="none", alpha=0.75
          ),
      )

    plt.tight_layout()
    plt.margins(0.1)
    plt.axis("on")
    plt.show()
    return fig, ax

def ADP(st):
    if st[-5:] != '.xlsx':
        st += '.xlsx'
    adp = Analyzer()
    print('Думаю..\n')
    adp.load_from_excel(st)
    adp.draw()
    adp.print_report()
    print('Нет иконок? проверьте положение logos.zip')

print('Введите название файла\nФайл и программа должны лежать в одной папке')
file_name = input()
ADP(file_name)

