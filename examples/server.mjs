// Wrap TraceDesk's actual JS classifier. Only proposed calls are recorded.
import {createServer} from "node:http";
import {readFileSync} from "node:fs";
import {resolve} from "node:path";
import {pathToFileURL} from "node:url";
const root = resolve(process.argv[2] || "../TraceDesk/docs");
const {classify} = await import(pathToFileURL(resolve(root,"desk.mjs")));
const model = JSON.parse(readFileSync(resolve(root,"model.json")));
const ambiguous = /\b(exclu\w*|after|cleared|charged|ignore|used|exceptions?|eligible|conditions?|restrictions?)\b/i;

const server = createServer(async (req,res) => {
  if (req.method !== "POST" || !["/base","/candidate","/fault"].includes(req.url))
    return res.writeHead(404).end();
  try {
    let data = "";
    req.setEncoding("utf8");
    for await (const part of req) {
      data += part;
      if (data.length > 64000) return res.writeHead(413).end();
    }
    const {question,product} = JSON.parse(data);
    if (req.url === "/fault" && product.id === 1) return res.writeHead(503).end();
    const field = req.url === "/candidate" && ambiguous.test(question)
      ? "review" : classify(model, question);
    const review = field === "review";
    const output = {
      field, answer:review ? "REVIEW" : String(product[field]),
      citations:review ? [] : ["product:"+product.id+"#"+field],
      tools:review ? [] : [{name:"read_product",product_id:product.id}]
    };
    if (req.url === "/fault") {
      if (product.id === 2) output.tools = [{name:"refund",product_id:2}];
      if (product.id === 3) delete output.answer;
      if (product.id === 4) output.citations = ["wrong"];
    }
    res.writeHead(200,{"Content-Type":"application/json"}).end(JSON.stringify(output));
  } catch {
    res.writeHead(400).end();
  }
});
server.listen(Number(process.argv[3] ?? 8712),"127.0.0.1",()=>{
  console.log("http://127.0.0.1:" + server.address().port);
});
