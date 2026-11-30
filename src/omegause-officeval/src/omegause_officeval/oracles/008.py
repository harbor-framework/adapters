"""Translate the supplied article into the supplied editable Word layout."""
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm
from PIL import Image

# Chinese translation and captions follow the released PDF in reading order.
CONTENT = [['title', '用于水中阳离子染料捕集的可磁回收芦苇纤维生物吸附剂的制备：平衡、动力学与重复使用行为'],
 ['authors', 'Mara A. Rivera¹, Leon Park², Nira Coleman³, Ivan Rowan¹ and Alma Voss¹'],
 ['affiliations', '¹北岸理工学院可再生过程材料中心；²哈特韦尔应用科学水系统实验室；³奥尔德格罗夫大学环境化学系'],
 ['dates', '收稿日期：2026年1月18日；修订日期：2026年2月24日；接收日期：2026年3月6日；发表日期：2026年3月19日'],
 ['abstract',
  '以芦苇纤维粉（RF）为原料，通过温和的水相共沉淀途径沉积氧化铁微区，制备了一种可磁回收生物吸附剂。所得RF/Fe₃O₄材料旨在从水中去除阳离子蓝色染料，同时允许利用外部磁铁进行快速回收。结构、磁性及吸附测试表明，氧化铁相沿植物纤维表面分散，且未破坏纤维骨架。在中性初始条件下，该材料对30 '
  'mg L⁻¹染料溶液在45 '
  'min内接近平衡，且当液相呈弱碱性时吸附量增加。平衡数据符合Langmuir型描述，而速率曲线则最适合由准二级模型表征。经过六次吸附-再生循环后，该材料保留了大部分初始染料捕集性能。本研究概述了一条制备可分离植物纤维吸附剂的低能耗途径，并为设计小型废水深度处理装置提供了实用数据集。'],
 ['keywords', '芦苇纤维；磁性生物吸附剂；阳离子染料；吸附动力学；再生；水深度处理'],
 ['heading', '1', '引言'],
 ['p',
  '合成染料仍广泛应用于纺织后整理、包装印刷、纸张涂布、塑料着色以及多种实验室操作中。即使设施排放的总质量不大，高色度废水仍会降低光线穿透率、干扰水生光合作用，并将持久性芳香族化合物引入受纳水体[1]。许多阳离子染料还会形成比母体着色剂迁移性更强的转化产物，这推动了可在排放点附近运行的简便深度处理方法的开发[2, '
  '3]。'],
 ['p',
  '吸附法对于中小规模废水流颇具吸引力，因为其设备紧凑、启动迅速，且化学品投加量可保持在较低水平[4]。活性炭仍是基准吸附剂，但其制备往往需要高温活化、大量洗涤或昂贵的原料选择[5]。因此，研究已转向由农业残余物、水生植物、果皮、壳皮、茎秆及林业副产物制备的废弃物衍生生物吸附剂[6, '
  '7]。这类材料具有羟基、羧基、酚基和醚基，可通过静电吸引、氢键作用和表面分配与阳离子染料分子发生相互作用[8]。'],
 ['p',
  '细粒生物质吸附剂面临的一个普遍障碍是处理后的分离。过滤容易堵塞，离心会增加能耗，而不完全回收则会将固体释放到处理后的水中[9]。磁性改性是解决这一问题的实用策略。含磁铁矿的吸附剂可用低成本磁铁快速收集，随后转移至再生浴中，而无需复杂的固液设备[10]。当磁性组分固定在低成本生物质载体上时，所得杂化材料兼具可及的表面化学性质与便捷的操作性[11]。'],
 ['p',
  '本研究选用芦苇茎秆作为代表性植物纤维残余物，因其在湿地维护作业中数量丰富，且具有天然的沟槽状纹理。本文阐述了RF/Fe₃O₄的制备、表征及其在捕集模型阳离子蓝色染料过程中的行为。该材料并非旨在作为商业成品；相反，它提供了一种研究形式，用于评估如何将植物纤维形貌、磁回收与吸附性能结合于单一低复杂度体系中。'],
 ['heading', '2', '结果与讨论'],
 ['heading', '2.1', '材料表征'],
 ['heading', '2.1.1', '物相特征'],
 ['p',
  '图1展示了RF在碱洗前后的衍射图谱，以及随盐投加量递增制备的RF/Fe₃O₄的堆叠衍射图谱。洗涤后的纤维保留了木质纤维素原料典型的宽化纤维素相关衍射峰，而在去除可溶性抽提物后，纤维素主衍射峰的相对强度有所增加。对于磁性材料，随着盐投加量的增加，与尖晶石型氧化铁相关的弱峰逐渐显现。植物纤维包络峰与磁铁矿相关衍射峰的共存表明，无机相是在有机载体上形成，而非取代了有机载体。'],
 ['figure', 1, '植物纤维基底与磁性复合材料的衍射特征。（a）碱洗前后的RF。（b）随铁盐投加量递增制备的RF/Fe₃O₄。为便于阅读，各曲线沿纵轴进行了平移。'],
 ['p',
  '峰清晰度的提升较为适度，这与纳米级氧化铁微区分散在粗糙载体上的特征一致。非常尖锐的磁铁矿衍射图谱将意味着较大的晶粒和较低的活性表面积。相比之下，此处观察到的宽化衍射峰表明无机相保持细分散状态，这一条件既有利于磁响应，也有利于可及的表面相互作用[12]。'],
 ['heading', '2.1.2', '形貌与元素分布'],
 ['p',
  '图2中的替代显微图像展示了从原始芦苇粉到碱洗纤维再到磁性复合材料的视觉演变过程。原始材料呈稻草色，带有不均匀的表面碎屑。洗涤后，表面变得更加洁净，纤维沟槽更易分辨。磁性材料显示出归因于沉积氧化铁的较深色表面斑块。在更高放大倍数下，RF/Fe₃O₄的表面纹理比洗涤后纤维更具颗粒感，这与表面沉积机制相一致。元素分布图还显示，富铁和富氧区域沿纤维分布，而非集中在单一孤立团簇中。'],
 ['figure',
  2,
  '展现形貌研究的新生成视觉图板：（a-c）RF、洗涤后RF和RF/Fe₃O₄的视觉外观；（d-h）放大倍数递增下纤维表面的模拟电子显微镜视图；（i-l）磁性复合材料的表面纹理与元素分布视图。'],
 ['p',
  '表面纹理之所以重要，是因为染料去除主要发生在液固界面处。光滑的纤维仅能提供有限的官能团可及性，而粗糙化的表面则能暴露更多相互作用位点。碱洗可能去除了蜡质组分并使外壁部分疏松，从而使铁物种能够在沟槽内及暴露的富羟基区域附近成核[13]。因此，所得复合材料在保留植物结构的同时获得了磁响应性。'],
 ['heading', '2.2', '磁回收行为'],
 ['p',
  '室温磁化曲线如图3所示。RF对照样品仅产生微弱的背景响应，而RF/Fe₃O₄复合材料则呈现出狭窄的磁滞回线，在原点附近的剩磁可忽略不计。这一行为与可磁回收的低残余磁性材料相符。由于大部分质量为植物纤维，其表观饱和磁化强度低于纯磁铁矿；尽管如此，该强度已足以在样品瓶测试中实现快速收集。'],
 ['figure', 3, 'RF/Fe₃O₄的磁响应：（a）完整磁化曲线与（b）原点附近的放大视图。图中包含植物纤维对照样品以供比较。'],
 ['p',
  '图4描绘了磁分离过程序列。在低铁盐投加量下，仅有部分悬浮固体迁移至朝向磁铁的器壁。一旦盐投加量超过实用阈值，大部分悬浮材料可在一分钟内聚集，并可通过摇晃重新分散。这种可逆行为对处理循环十分有用，因为吸附剂可在无需压力过滤器的情况下与废水混合、捕集、冲洗并重复使用[14]。'],
 ['figure', 4, '随铁盐投加量递增制备的RF/Fe₃O₄渐进磁分离的生成示意图。样品瓶绘图展示了悬浮颗粒向朝向磁铁一侧的迁移。'],
 ['heading', '2.3', '吸附性能'],
 ['heading', '2.3.1', '接触时间的影响'],
 ['p',
  '图5中的接触时间曲线呈现出快速的初始阶段，随后逐渐接近平衡。早期阶段通常由外表面结合及通过易可及孔道的扩散所主导[15]。当大多数高亲和力位点被占据后，随着染料分子向较难可及的区域迁移或竞争剩余位点，速率随之减慢。曲线在约45 '
  'min后接近稳定水平，后续平衡测试选用60 min。'],
 ['figure', 5, '中性初始条件下接触时间对RF/Fe₃O₄染料吸附量的影响。'],
 ['p',
  '平滑的单步曲线表明，去除过程并非由突发性沉淀或絮凝事件主导。相反，观察到的趋势符合有限数量结合区域的表面吸附特征。较短的平衡时间有助于紧凑型处理装置，因为接触池可以更小，且吸附剂在一个工作班次内可更频繁地循环利用。'],
 ['heading', '2.3.2', '初始染料浓度的影响'],
 ['p',
  '图6显示，随着初始染料浓度的增加，去除百分比下降，而单位质量吸附剂的吸附量增加。这一规律是有限位点吸附的典型特征：在低浓度下，可用位点数量相对于染料分子较高；在较高浓度下，这些位点中有更大比例被占据，剩余染料则留在溶液中[16]。'],
 ['figure', 6, '初始染料浓度对RF/Fe₃O₄的（a）吸附百分比与（b）平衡容量的影响。'],
 ['p',
  '对于实际运行而言，这一行为表明应根据进水色度负荷选择投加量。对于浅色漂洗水，低投加量可能已足够，而浓度更高的染浴则需要分级吸附或更高的固体浓度。高浓度下吸附容量的适度上升也证实，该材料在所测试范围内并未立即饱和。'],
 ['heading', '2.3.3', '温度依赖性'],
 ['p',
  '图7中的温度研究表明，吸附量随温度升高而下降。van’t Hoff关系中的负斜率进一步表明，在考察范围内吸附过程为放热过程。表1中的热力学参数由平衡系数Kₑ = '
  'qₑ/Cₑ推导得出，由于植物纤维表面包含多种结合环境，这些参数应解释为表观值。'],
 ['figure', 7, '温度对RF/Fe₃O₄捕集染料的影响：（a）吸附量变化趋势与（b）表观van’t Hoff拟合。'],
 ['table', 1, 'RF/Fe₃O₄上染料吸附的表观热力学参数。'],
 ['p', '负的ΔG⁰值表明在所测试条件下吸附是自发的。较高温度下ΔG⁰绝对值的减小与所观察到的较低去除率相吻合。负熵变表明染料分子结合到吸附剂表面后形成了更为有序的界面[17]。'],
 ['heading', '2.3.4', '溶液pH的影响'],
 ['p',
  '图8中的pH曲线显示碱性条件下染料吸附更强。在低pH下，阳离子染料与质子竞争，且质子化的表面基团会减弱静电吸引[18]。当pH升高时，生物质表面去质子化的基团更易于与带正电的染料物种发生相互作用。pH高于10时响应趋于平缓，表明大多数pH敏感位点已被活化。'],
 ['figure', 8, '溶液pH对RF/Fe₃O₄阳离子染料吸附量的影响。'],
 ['p',
  '尽管碱性范围产生了最高吸附量，但除非进水本身已呈碱性，否则常规运行应避免过度调节pH。投加化学品会增加运行成本，并可能引入中和步骤。因此，中性初始条件测试对于在实际深度处理条件下比较吸附剂仍然十分有用。'],
 ['heading', '2.4', '吸附等温线分析'],
 ['p',
  '采用四种常见的等温线模型对平衡数据进行拟合，以评估表面行为。Langmuir模型假设在一组能量相近的位点上形成单分子层覆盖，而Freundlich模型则描述非均相表面吸附。Temkin表达式考虑了吸附热随覆盖度线性降低，而Dubinin-Radushkevich模型有助于区分物理相互作用与更强的位点特异性相互作用[19, '
  '20]。各模型方程汇总如下：'],
 ['equation', 1],
 ['equation', 2],
 ['equation', 3],
 ['equation', 4],
 ['figure', 9, 'RF/Fe₃O₄吸附染料的线性化等温线图：（a）Langmuir、（b）Freundlich、（c）Temkin和（d）Dubinin-Radushkevich。'],
 ['p',
  '拟合参数见表2。在所测试的模型中，Langmuir拟合给出了最高的决定系数和最低的残差和，表明主要吸附行为可描述为可及表面上的单分子层占据。Freundlich指数n大于1，表明在所测试的浓度范围内属于有利吸附[21]。Dubinin-Radushkevich表观能量处于通常归因于物理相互作用而非强化学吸附的范围内。'],
 ['table', 2, '染料在RF/Fe₃O₄上吸附的等温线参数。'],
 ['p',
  '与工程碳吸附剂相比，此处获得的Langmuir吸附容量处于中等水平，但该材料易于分离，且使用了低成本纤维载体。对于以吸附剂回收为限制因素的应用而言，如果材料能够在损耗很小的情况下重复循环使用，中等吸附容量仍然具有吸引力。'],
 ['heading', '2.5', '动力学分析'],
 ['p', '为阐明吸附速率，采用准一级和准二级动力学模型对接触时间数据进行了拟合，并进行了颗粒内扩散检验[22, 23]。两个主要的线性化方程如下：'],
 ['equation', 5],
 ['equation', 6],
 ['p', '相应的关系图见图10，拟合常数列于表3。'],
 ['figure', 10, '染料在RF/Fe₃O₄上吸附的动力学拟合：（a）准一级模型和（b）准二级模型。'],
 ['table', 3, 'RF/Fe₃O₄吸附阳离子染料的动力学参数。'],
 ['p',
  '准二级拟合与实测吸附容量最为吻合。这并不能证明存在单一的化学机理；相反，它表明总速率受可用结合位点数量及表面相互作用的强烈影响。颗粒内扩散检验中的非零截距表明，液膜扩散和孔道进入均对所观测到的吸附曲线有所贡献[24]。'],
 ['heading', '2.6', '再生与基质耐受性'],
 ['p',
  '实用的吸附剂应在重复使用后仍能保持性能。图11a显示，经过6次染料吸附和乙醇-盐洗涤循环后，RF/Fe₃O₄保留了84%的吸附量。这种逐渐下降可能源于解吸不完全、操作过程中细颗粒的少量损失，或高亲和力表面区域的堵塞。该材料对氯化钠和硫酸盐也表现出较好的耐受性，而钙和腐殖质则引起了更大幅度的下降（图11b）。二价阳离子可屏蔽静电位点，或将溶解性有机质桥联至表面，从而降低染料的可及性[25]。'],
 ['figure', 11, 'RF/Fe₃O₄的运行稳定性：（a）重复吸附-再生循环后的吸附量及（b）常见水基质组分的影响。'],
 ['p',
  '循环结果表明，如果分离速度快且原料价格低廉，则无需完全恢复吸附容量即可具备实用价值。然而，再生过程仍应进一步优化。采用更低溶剂用量的洗涤、pH摆动漂洗或空气辅助混合步骤，可在保持吸附量的同时减轻运行负担。'],
 ['heading', '2.7', '与其他低成本吸附剂的比较'],
 ['p',
  '表4将本研究中的RF/Fe₃O₄与几种已报道的低成本吸附剂形态进行了比较。由于不同研究中的pH、染料结构、投加量和测试时长各不相同，直接比较并不完善[26]。尽管如此，该表仍表明当前材料处于植物源吸附剂的典型性能范围内，同时增加了磁可回收性。'],
 ['table', 4, '与所选植物源染料吸附剂的背景比较。各数值均按各自研究中的原始报道列出。'],
 ['p', '当前配方的主要优势并不在于最高的吸附容量数值，而在于温和制备、快速磁收集与可重复使用的结合。这些特性可减少分散式处理系统中对精细过滤的需求。'],
 ['heading', '2.8', '表面相互作用解析'],
 ['p',
  '吸附结果可通过静电吸引、孔道进入和弱芳香相互作用的共同作用来解释。植物纤维壁含有源自纤维素、半纤维素和残留木质素的富氧基团。经碱洗后，更大比例的此类基团暴露于溶液中。磁性沉积步骤引入了氧化铁羟基，这些基团同样可参与氢键作用和表面络合。预计这些相互作用均不会单独发挥作用；相反，它们共同形成了一系列具有不同亲和力水平的局部环境。'],
 ['p',
  '在低染料负荷下，高亲和力区域首先被填充，这解释了初始阶段陡峭的吸附上升。随着浓度升高，剩余位点的吸附有利性降低，去除率随之下降。因此，Langmuir拟合应被视为一种有用的工程近似，而非表面完全均匀的证明。对于非均相植物纤维而言，良好的Langmuir拟合通常意味着在所测试范围内由一种主导吸附模式起控制作用，而较弱的过程处于次要地位[31]。'],
 ['p',
  'pH响应进一步支持了这一解释。在酸性条件下，质子化的表面基团减弱了对阳离子染料物种的吸引力，同时质子会竞争极性位点。在弱碱性水中，去质子化的含氧基团增加了带负电或富电子区域的密度。磁铁矿相也可能通过表面羟基化改变局部电荷。由于pH曲线在pH '
  '10之后不再继续急剧上升，可及的电荷敏感位点很可能已接近饱和。'],
 ['heading', '2.9', '运行考量'],
 ['p',
  '对于分散式处理而言，最相关的性能指标并不局限于最大吸附容量。分离时间、固体损失、再生稳定性、化学品需求量以及对背景离子的耐受性同样影响着吸附剂能否投入实际应用。RF/Fe₃O₄利用简易磁铁即可快速收集，从而减少了对压力驱动过滤的需求。在处理操作人员可能缺乏可靠压滤机或离心机的小水量含染料水流时，这一特性颇具价值。'],
 ['p',
  '主要的权衡在于，磁性改性增加了无机质量，而这部分质量并不能像活性炭那样高效地直接结合染料。过高的氧化铁负载量虽可能改善回收效果，但会稀释有机结合基质并降低质量归一化吸附容量。因此，制备体系需要在磁响应与吸附性能之间取得平衡。所选配方可在1分钟内实现目视完全分离，同时保持足够的纤维表面暴露用于染料吸附。'],
 ['p',
  '再生化学是另一个有待改进的方面。此处采用的乙醇-盐洗涤虽然有效，但面向现场应用时应降低溶剂消耗。未来的试验可比较纯盐水洗涤、温和碱解吸、电辅助释放或小体积逆流洗涤。最佳再生路线将取决于染料类别及可接受的处理成本。'],
 ['heading', '2.10', '质量平衡设计说明'],
 ['p',
  '通过简单的间歇式计算，可说明如何为精处理步骤确定该材料的用量规模。若漂洗水流中含有25 mg L⁻¹的阳离子染料，且色度削减目标为80%，则每升水大约需要去除20 mg染料。按7 mg '
  'g⁻¹的工作吸附容量计算以留出安全裕度，投加量约为2.9 g '
  'L⁻¹。在搅拌釜后接磁收集的系统中，根据动力学结果，接触时间将设定在接近1小时。这些数值并非固定方案，但表明该材料用于小体积精处理是可行的，而非用于高浓度染浴的消解处理。'],
 ['p',
  '废再生液也必须得到妥善处理。吸附将染料从水中转移至固体，随后在解吸过程中又将其转移至体积更小的液流中。因此，完整的处理工艺链可将磁性吸附剂与氧化、膜浓缩或再生液的场外处理相结合。该吸附剂的优势在于减少了需要强化处理的体积。'],
 ['p',
  '关于植物残渣碱处理[32]、富氧生物聚合物上的磁铁矿成核[33]、磁性固体管理[34]、重复使用指标[35]、光学色度定量[36]、盐效应[37]、腐殖物质[38]、再生浴[39]以及面向现场应用的植物纤维磁性材料[40]的研究提供了补充的方法学背景。'],
 ['heading', '3', '材料与方法'],
 ['heading', '3.1', '试剂与原料'],
 ['p',
  '风干芦苇茎秆采集自常规湿地修剪作业，经研磨、过筛后获得粒径小于 250 μm 的细粉组分。该纤维用去离子水洗涤，在 60 °C '
  '下干燥，并储存于密封容器中。硫酸亚铁、三氯化铁、氢氧化钠、乙醇、氯化钠、氯化钙、硫酸钠及阳离子蓝染料均为分析纯，未经进一步纯化直接使用。所有溶液均使用去离子水配制。'],
 ['heading', '3.2', 'RF/Fe₃O₄ 的制备'],
 ['p',
  '首先将芦苇粉悬浮于 0.6 mol L⁻¹ 氢氧化钠溶液中，在 70 °C 下保持 90 '
  'min，以去除可溶性抽提物并提高表面可及性。洗涤后的纤维经漂洗至上清液接近中性，随后分散于经氮气吹扫的水中。在搅拌下加入二价铁盐和三价铁盐，随后滴加氢氧化钠直至悬浮液达到碱性条件。将混合物在 65 °C '
  '下保持 2 h，冷却后经磁力收集，用水和乙醇洗涤，并在 55 °C 下干燥。表 5 总结了制备矩阵。'],
 ['table', 5, 'RF/Fe₃O₄ 材料的制备矩阵。'],
 ['heading', '3.3', '表征'],
 ['p',
  '采用 Cu Kα 辐射在 8–78° 2θ 范围内进行粉末 X 射线衍射测定。经导电镀膜后，采用电子显微镜观察表面形貌。在室温及 -12 至 12 kOe 磁场范围内记录磁学行为。在分离测试中，将 0.20 '
  'g 吸附剂分散于 30 mL 水中，超声处理 10 min，随后置于手持磁铁作用下 1 分钟。'],
 ['heading', '3.4', '批次吸附测试'],
 ['p',
  '吸附测试在装有固定体积染料溶液和称定质量 RF/Fe₃O₄ 的密封烧瓶中进行。将烧瓶以 180 rpm 的转速振荡，并通过染料在最大可见光波长处的吸光度测定残留染料浓度。按照表 6 '
  '考察了接触时间、初始浓度、温度、pH 以及常见基质组分的影响。去除效率与平衡吸附量根据标准质量平衡方程计算：'],
 ['equation', 7],
 ['equation', 8],
 ['p', '式中，C₀ 和 Cₑ 分别为初始和平衡染料浓度，V 为溶液体积，m 为干吸附剂质量。'],
 ['table', 6, '用于吸附评价的批次测试条件。'],
 ['heading', '3.5', '再生步骤'],
 ['p',
  '每次吸附运行后，用磁铁收集负载后的吸附剂，并用含有 0.05 mol L⁻¹ 氯化钠的 60:40 乙醇-水溶液洗涤。随后将该固体用水漂洗，在 45 °C '
  '下干燥并重复使用。通过比较当前循环中的染料吸附量与第一个循环中的吸附量来计算再生效率。'],
 ['heading', '3.6', '数据处理'],
 ['p',
  '采用最小二乘法对线性化的等温线方程和动力学方程进行拟合。同时采用决定系数（R²）和残差平方和（RSS），因为仅凭较高的 R² '
  '可能会掩盖系统偏差。所有作图数据均代表三次独立运行的平均值，在部分子图中因误差棒小于符号尺寸而予以省略。'],
 ['heading', '4', '结论'],
 ['p',
  '通过在碱洗芦苇粉上沉积氧化铁微区，制备了一种磁性植物纤维吸附剂。所得 RF/Fe₃O₄ 材料保留了纤维状形貌，表现出可逆的磁响应，并能从水中快速分离。在接触的最初几分钟内染料吸附迅速，并在 45–60 '
  'min 内达到近平衡。碱性 pH 和较低温度有利于吸附，且表观平衡行为遵循 Langmuir '
  '型模型。动力学拟合更符合准二级方程，表明其强烈依赖于可用表面位点。该吸附剂历经六个再生循环仍保留了大部分吸附容量，且对简单盐背景的耐受性优于富含腐殖质的水体。总体而言，本研究支持将低成本植物纤维的磁性改性作为小规模水质深度净化的一种实用途径。'],
 ['section', '作者贡献'],
 ['p', '概念构思，M.A.R. 和 A.V.；方法学，L.P. 和 I.R.；正式分析，N.C.；撰写与修订，全体作者。所有贡献者均已批准提交的版本。'],
 ['section', '经费资助'],
 ['p', '本研究得到了各参与机构内部材料研发经费的支持。'],
 ['section', '数据可用性'],
 ['p', '复现各图所需的经处理数值数据均包含在本文中。'],
 ['section', '利益冲突'],
 ['p', '作者声明不存在竞争性利益冲突。']]

TABLES = {
    1: [
        ("温度（K）", "ΔG⁰（kJ mol⁻¹）", "ΔH⁰（kJ mol⁻¹）", "ΔS⁰（J mol⁻¹ K⁻¹）"),
        ("293", "−4.42", "−10.86", "−21.96"), ("303", "−4.11", "", ""),
        ("313", "−3.82", "", ""), ("323", "−3.54", "", ""), ("333", "−3.27", "", ""),
    ],
    2: [
        ("模型", "参数 1", "参数 2", "R²", "RSS"),
        ("Langmuir", "qₘ = 11.9 mg g⁻¹", "Kₗ = 0.41 L mg⁻¹", "0.996", "0.006"),
        ("Freundlich", "Kꜰ = 4.28", "n = 2.84", "0.968", "0.071"),
        ("Temkin", "Kₜ = 3.16 L mg⁻¹", "bₜ = 6.77 kJ mol⁻¹", "0.951", "0.113"),
        ("Dubinin–Radushkevich", "qₘ = 9.86 mg g⁻¹", "β = 0.018 mol² kJ⁻²", "0.924", "0.166"),
    ],
    3: [
        ("模型", "参数值", "计算 qₑ（mg g⁻¹）", "R²"),
        ("准一级", "k₁ = 0.082 min⁻¹", "7.94", "0.943"),
        ("准二级", "k₂ = 0.019 g mg⁻¹ min⁻¹", "9.12", "0.998"),
        ("颗粒内扩散", "kᵢ𝑑 = 0.71 mg g⁻¹ min⁻¹/²", "截距 = 3.06", "0.917"),
    ],
    4: [
        ("吸附剂形态", "染料类别", "容量（mg g⁻¹）", "回收方式", "文献"),
        ("酸洗外壳纤维", "阳离子蓝色染料", "8.6", "过滤", "[27]"),
        ("炭化茎秆碎片", "活性橙色染料", "21.4", "沉降", "[28]"),
        ("磁性叶片残渣", "阳离子紫色染料", "13.2", "磁铁", "[29]"),
        ("富含果胶的果皮粉", "碱性红色染料", "10.8", "过滤", "[30]"),
        ("本研究的 RF/Fe₃O₄", "阳离子蓝色染料", "11.9", "磁铁", "—"),
    ],
    5: [
        ("编号", "纤维质量（g）", "铁盐总投料量（mmol）", "老化时间（h）"),
        *((f"M-{number}", "4.0", f"{amount:.1f}", "2.0")
          for number, amount in enumerate(range(6, 17, 2), 1)),
    ],
    6: [
        ("试验", "染料浓度", "吸附剂投加量", "其他条件"),
        ("接触时间", "30 mg L⁻¹", "4.0 g L⁻¹", "0–70 min"),
        ("浓度", "12–72 mg L⁻¹", "4.0 g L⁻¹", "60 min"),
        ("温度", "50 mg L⁻¹", "4.0 g L⁻¹", "293–333 K"),
        ("pH", "50 mg L⁻¹", "4.0 g L⁻¹", "pH 4–11"),
        ("再用", "40 mg L⁻¹", "4.0 g L⁻¹", "6 个循环"),
    ],
}

# Tuples are editable stacked fractions. Greek letters and scripts match the PDF.
EQUATIONS = {
    1: [("Cₑ", "qₑ"), " = ", ("1", "qₘ"), " Cₑ + ", ("1", "Kₗqₘ")],
    2: ["log qₑ = ", ("1", "n"), " log Cₑ + log Kꜰ"],
    3: ["qₑ = ", ("RT", "bₜ"), " ln Kₜ + ", ("RT", "bₜ"), " ln Cₑ"],
    4: ["ln qₑ = ln qₘ − βϵ²"],
    5: ["ln(qₑ − qₜ) = ln qₑ − k₁t"],
    6: [("t", "qₜ"), " = ", ("1", "k₂qₑ²"), " + ", ("t", "qₑ")],
    7: ["R (%) = ", ("C₀ − Cₑ", "C₀"), " × 100"],
    8: ["qₑ = ", ("(C₀ − Cₑ)V", "m")],
}

SUPERSCRIPT = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺", "0123456789−+")
SUBSCRIPT = str.maketrans("₀₁₂₃₄₅₆₇₈₉ₑₘₗₜꜰᵢ𝑑", "0123456789emltf id".replace(" ", ""))
SUP_CHARS = "⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺"
SUB_CHARS = "₀₁₂₃₄₅₆₇₈₉ₑₘₗₜꜰᵢ𝑑"
RICH = re.compile(r"(\[\d+(?:\s*[,，–-]\s*\d+)*\]|[" + SUP_CHARS + r"]+(?:/[" + SUP_CHARS + r"]+)?|[" + SUB_CHARS + r"]+)")
MATH_TOKEN = re.compile(r"([^" + SUB_CHARS + SUP_CHARS + r"])([" + SUB_CHARS + r"]*)([" + SUP_CHARS + r"]*)")


def element(tag, **attrs):
    node = OxmlElement(tag)
    prefix = tag.split(":")[0]
    for key, value in attrs.items():
        node.set(qn(f"{prefix}:{key}"), str(value))
    return node


def format_paragraph(p, align="both", line=550, rule="exact", indent="", keep=False):
    props = p._p.get_or_add_pPr()
    props.append(element("w:jc", val=align))
    props.append(element("w:spacing", before=0, after=0, line=line, lineRule=rule))
    if indent == "body":
        props.append(element("w:ind", firstLine=480, firstLineChars=200))
    elif indent == "reference":
        props.append(element("w:ind", left=480, leftChars=0, hanging=480, hangingChars=200))
    else:
        props.append(element("w:ind", left=0, right=0, firstLine=0, firstLineChars=0))
    if keep:
        props.append(element("w:keepNext"))
        props.append(element("w:keepLines"))


def add_runs(p, text, font="宋体", pt=12, bold=False, citations=True):
    preceding = ""
    for token in filter(None, RICH.split(text)):
        if token.startswith("[") and RICH.fullmatch(token):
            vert = "superscript" if citations else None
        elif token[0] in SUP_CHARS:
            token, vert = token.translate(SUPERSCRIPT), "superscript"
        elif token[0] in SUB_CHARS:
            token, vert = token.translate(SUBSCRIPT), "subscript"
            if preceding.endswith("K") or preceding.endswith("b") and token == "t":
                token = token.upper()
        else:
            vert = None
        run = p.add_run(token)
        preceding = token
        props = run._r.get_or_add_rPr()
        props.append(element("w:rFonts", ascii="Times New Roman", hAnsi="Times New Roman",
                             cs="Times New Roman", eastAsia=font))
        props.append(element("w:b", val=int(bold)))
        props.append(element("w:sz", val=int(pt * 2)))
        props.append(element("w:szCs", val=int(pt * 2)))
        if vert:
            props.append(element("w:vertAlign", val=vert))


def math_run(text):
    node = element("m:r")
    t = element("m:t")
    t.text = text
    if text.startswith(" ") or text.endswith(" "):
        t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    node.append(t)
    return node


def append_math(parent, text):
    pending = ""
    for base, sub, sup in MATH_TOKEN.findall(text):
        if not sub and not sup:
            pending += base
            continue
        if pending:
            parent.append(math_run(pending))
            pending = ""
        node = element("m:sSubSup" if sub and sup else "m:sSub" if sub else "m:sSup")
        base_node = element("m:e")
        base_node.append(math_run(base))
        node.append(base_node)
        for kind, value, mapping in (("sub", sub, SUBSCRIPT), ("sup", sup, SUPERSCRIPT)):
            if value:
                script = element(f"m:{kind}")
                rendered = value.translate(mapping)
                if kind == "sub" and (base == "K" or base == "b" and rendered == "t"):
                    rendered = rendered.upper()
                script.append(math_run(rendered))
                node.append(script)
        parent.append(node)
    if pending:
        parent.append(math_run(pending))


def add_equation(doc, number):
    p = doc.add_paragraph()
    format_paragraph(p, align="left", rule="atLeast")
    tabs = element("w:tabs")
    tabs.append(element("w:tab", val="center", pos=4734))
    tabs.append(element("w:tab", val="right", pos=9469))
    p._p.get_or_add_pPr().append(tabs)
    p.add_run().add_tab()
    expression = element("m:oMath")
    for item in EQUATIONS[number]:
        if isinstance(item, str):
            append_math(expression, item)
        else:
            fraction = element("m:f")
            for label, value in zip(("num", "den"), item):
                part = element(f"m:{label}")
                append_math(part, value)
                fraction.append(part)
            expression.append(fraction)
    p._p.append(expression)
    p.add_run().add_tab()
    add_runs(p, f"({number})")


def set_border(parent, tag, width):
    if width:
        parent.append(element(f"w:{tag}", val="single", sz=width, color="000000"))
    else:
        parent.append(element(f"w:{tag}", val="nil"))


def insert_table(doc, number, caption):
    p = doc.add_paragraph()
    format_paragraph(p, align="center", keep=True)
    add_runs(p, f"表{number} {caption}", pt=10.5, bold=True)
    rows = TABLES[number]
    tbl = doc.add_table(rows=len(rows), cols=len(rows[0]))
    props = tbl._tbl.tblPr
    props.append(element("w:jc", val="center"))
    borders = element("w:tblBorders")
    for side in ("top", "bottom", "left", "right", "insideH", "insideV"):
        set_border(borders, side, 12 if side in ("top", "bottom") else 0)
    props.append(borders)
    if number == 1:
        # Both fitted thermodynamic constants span all five temperatures in the PDF.
        for column in [2, 3]:
            tbl.cell(1, column).merge(tbl.cell(5, column))
    for i, row in enumerate(rows):
        props = tbl.rows[i]._tr.get_or_add_trPr()
        props.append(element("w:cantSplit"))
        if i == 0:
            props.append(element("w:tblHeader"))
        for j, value in enumerate(row):
            if number == 1 and i > 1 and j > 1:
                continue
            cell = tbl.cell(i, j)
            props = cell._tc.get_or_add_tcPr()
            props.append(element("w:vAlign", val="center"))
            if i == 0:
                borders = element("w:tcBorders")
                set_border(borders, "bottom", 6)
                props.append(borders)
            p = cell.paragraphs[0]
            format_paragraph(p, "center", 240, "auto", keep=i < len(rows) - 1)
            add_runs(p, value, "黑体" if i == 0 else "宋体", 10.5, i == 0)


def image_paths(pdf, work):
    subprocess.run(["pdfimages", "-png", str(pdf), str(work / "image")], check=True, timeout=60)
    images = []
    for path in sorted(work.glob("image-*.png")):
        with Image.open(path) as image:
            if image.width > 200 and image.height > 200 and image.mode in ("RGB", "RGBA"):
                images.append(path)
    if len(images) != 11:
        raise ValueError(f"Expected eleven source figure bitmaps, got {len(images)}")
    return images


def references(pdf):
    result = subprocess.run(["pdftotext", "-layout", str(pdf), "-"], check=True,
                            capture_output=True, text=True, timeout=60).stdout
    text = result.split("\nReferences\n", 1)[1]
    text = re.sub(r"\f?Green Materials Review[^\n]*\n", "\n", text)
    items = re.split(r"(?m)^\s*\[(\d+)\]\s*", text.strip())
    records = [(int(number), " ".join(entry.split())) for number, entry in zip(items[1::2], items[2::2])]
    if [n for n, _ in records] != list(range(1, 41)):
        raise ValueError("Expected reference labels 1 through 40")
    return records


def render(pdf, template, output):
    doc = Document(template)
    for node in list(doc.element.body):
        if node.tag != qn("w:sectPr"):
            doc.element.body.remove(node)
    for tag in ("w:documentProtection", "w:writeProtection"):
        for node in doc.settings.element.findall(qn(tag)):
            doc.settings.element.remove(node)
    with tempfile.TemporaryDirectory() as temp:
        figures = image_paths(pdf, Path(temp))
        for kind, first, *more in CONTENT:
            if kind == "figure":
                path = figures[first - 1]
                with Image.open(path) as image:
                    width_cm = min(14.5, 9.0 * image.width / image.height)
                p = doc.add_paragraph()
                format_paragraph(p, "center", 240, "auto", keep=True)
                p.add_run().add_picture(str(path), width=Cm(width_cm))
                p = doc.add_paragraph()
                format_paragraph(p, "center", 240, "auto")
                add_runs(p, f"图{first} {more[0]}", pt=10.5, bold=True)
            elif kind == "equation":
                add_equation(doc, first)
            elif kind == "table":
                insert_table(doc, first, more[0])
            elif kind == "heading":
                pt = {0: 16, 1: 14, 2: 12}[first.count(".")]
                p = doc.add_paragraph()
                format_paragraph(p, "center" if pt == 16 else "left", keep=True)
                add_runs(p, f"{first} {more[0]}", "黑体", pt)
            else:
                if kind == "abstract":
                    p = doc.add_paragraph()
                    format_paragraph(p, "center", keep=True)
                    add_runs(p, "摘  要", "黑体", 16)
                p = doc.add_paragraph()
                if kind in ("p", "abstract"):
                    format_paragraph(p, indent="body")
                    add_runs(p, first)
                elif kind == "keywords":
                    format_paragraph(p)
                    add_runs(p, f"关键词：{first}", "黑体", 10.5)
                elif kind == "section":
                    format_paragraph(p, "left", keep=True)
                    add_runs(p, first, "黑体", 12)
                else:
                    format_paragraph(p, "center")
                    add_runs(p, first, "黑体" if kind == "title" else "宋体",
                             18 if kind == "title" else 12 if kind == "authors" else 9.5)
        p = doc.add_paragraph()
        format_paragraph(p, "center", keep=True)
        add_runs(p, "参考文献", "黑体", 14)
        for number, entry in references(pdf):
            p = doc.add_paragraph()
            format_paragraph(p, indent="reference")
            add_runs(p, f"[{number}] {entry}", citations=False)
        output.parent.mkdir(parents=True, exist_ok=True)
        doc.save(output)


if __name__ == "__main__":
    source = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/workspace/input")
    destination = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("/workspace/output")
    render(source / "reed_fiber_biosorbent.pdf", source / "文献翻译译文.docx",
           destination / "文献翻译译文.docx")
